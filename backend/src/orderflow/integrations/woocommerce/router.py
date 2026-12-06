import hashlib
import re

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import SecretStr, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from cryptography.fernet import InvalidToken

from orderflow.integrations.woocommerce.adapter import (
    WooCommerceAPIError,
    WooCommerceAdapter,
    get_store_source_key,
)
from orderflow.integrations.woocommerce.connection import (
    allowed_store_urls,
    get_saved_adapter,
    get_saved_connection,
    save_connection,
)
from orderflow.integrations.woocommerce.schemas import (
    CatalogSyncResponse,
    ConnectStoreRequest,
    FullCatalogSyncRequest,
    StoreConnectionResponse,
    WooOrder,
    WooProduct,
)
from orderflow.integrations.woocommerce.security import verify_webhook_signature
from orderflow.integrations.woocommerce.service import (
    WooCommerceSyncConflictError,
    receive_order,
    sync_products,
)
from orderflow.modules.catalog.service import lock_catalog_sync
from orderflow.modules.identity.dependencies import require_roles
from orderflow.shared.config import get_settings
from orderflow.shared.db.session import get_db_session


router = APIRouter(tags=["woocommerce"])
admin_access = require_roles("ADMIN")


def _secret_value(value: SecretStr | None) -> str | None:
    if value is None:
        return None
    secret = value.get_secret_value().strip()
    return secret or None


def get_woocommerce_adapter() -> WooCommerceAdapter:
    settings = get_settings()
    base_url = (settings.woocommerce_base_url or "").strip()
    consumer_key = _secret_value(settings.woocommerce_consumer_key)
    consumer_secret = _secret_value(settings.woocommerce_consumer_secret)
    if not base_url or not consumer_key or not consumer_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WooCommerce API credentials are not configured",
        )
    try:
        get_store_source_key(base_url)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WooCommerce base URL is invalid",
        ) from error
    return WooCommerceAdapter(base_url, consumer_key, consumer_secret)


@router.get("/integrations/woocommerce/connection", response_model=StoreConnectionResponse)
async def get_woocommerce_connection(
    session: AsyncSession = Depends(get_db_session),
    _: object = Depends(admin_access),
) -> StoreConnectionResponse:
    allowed_urls = allowed_store_urls(get_settings())
    connection = await get_saved_connection(session)
    if connection is not None:
        base_url = connection.base_url if connection.base_url in allowed_urls else None
    else:
        try:
            base_url = get_woocommerce_adapter().base_url.rstrip("/")
        except HTTPException:
            base_url = None
    return StoreConnectionResponse(base_url=base_url, allowed_urls=allowed_urls)


@router.post("/integrations/woocommerce/connection", response_model=CatalogSyncResponse)
async def connect_woocommerce_store(
    payload: ConnectStoreRequest,
    session: AsyncSession = Depends(get_db_session),
    _: object = Depends(admin_access),
) -> CatalogSyncResponse:
    settings = get_settings()
    base_url = payload.base_url.strip().rstrip("/")
    if base_url not in allowed_store_urls(settings):
        raise HTTPException(status_code=400, detail="WooCommerce store URL is not configured")
    key = payload.consumer_key.get_secret_value().strip()
    secret = payload.consumer_secret.get_secret_value().strip()
    if not re.fullmatch(r"ck_[0-9a-fA-F]{40}", key) or not re.fullmatch(r"cs_[0-9a-fA-F]{40}", secret):
        raise HTTPException(status_code=400, detail="Invalid WooCommerce API key format")

    adapter = WooCommerceAdapter(base_url, key, secret)
    await lock_catalog_sync(session)
    products = await _fetch_store_products(adapter)
    await save_connection(session, settings, base_url, key, secret)
    return await _sync_store_products(session, adapter, products)


@router.post("/integrations/woocommerce/sync/products", response_model=CatalogSyncResponse)
async def post_sync_products(
    session: AsyncSession = Depends(get_db_session),
    _: object = Depends(admin_access),
) -> CatalogSyncResponse:
    await lock_catalog_sync(session)
    adapter = await _get_active_woocommerce_adapter(session)
    return await _sync_store_products(session, adapter, await _fetch_store_products(adapter))


@router.post("/integrations/woocommerce/sync/products/full", response_model=CatalogSyncResponse)
async def post_full_sync_products(
    payload: FullCatalogSyncRequest,
    session: AsyncSession = Depends(get_db_session),
    _: object = Depends(admin_access),
) -> CatalogSyncResponse:
    await lock_catalog_sync(session)
    adapter = await _get_active_woocommerce_adapter(session)
    if payload.base_url.rstrip("/") != adapter.base_url.rstrip("/"):
        raise HTTPException(status_code=409, detail="WooCommerce store connection has changed")
    products = await _fetch_store_products(adapter)
    return await _sync_store_products(session, adapter, products, replace_catalog=True)


async def _get_active_woocommerce_adapter(session: AsyncSession) -> WooCommerceAdapter:
    settings = get_settings()
    connection = await get_saved_connection(session)
    if connection is None:
        return get_woocommerce_adapter()
    if connection.base_url not in allowed_store_urls(settings):
        raise HTTPException(status_code=503, detail="WooCommerce store URL is not configured")
    try:
        return get_saved_adapter(connection, settings)
    except InvalidToken as error:
        raise HTTPException(status_code=503, detail="Reconnect the WooCommerce store") from error


async def _fetch_store_products(adapter: WooCommerceAdapter) -> list[WooProduct]:
    try:
        return await adapter.fetch_products()
    except WooCommerceAPIError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


async def _sync_store_products(
    session: AsyncSession, adapter: WooCommerceAdapter, products: list[WooProduct],
    *,
    replace_catalog: bool = False,
) -> CatalogSyncResponse:
    source = get_store_source_key(adapter.base_url)
    try:
        counts = await sync_products(session, source, products, replace_catalog=replace_catalog)
    except WooCommerceSyncConflictError as error:
        raise HTTPException(
            status_code=409,
            detail="WooCommerce products conflict with the local catalog",
        ) from error

    return CatalogSyncResponse(source=source, **counts)


@router.post("/webhooks/woocommerce/order-created")
async def post_order_created_webhook(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> JSONResponse:
    body = await request.body()
    signature = request.headers.get("X-WC-Webhook-Signature")
    if signature is None and re.fullmatch(rb"webhook_id=[0-9]+", body):
        return JSONResponse(status_code=status.HTTP_200_OK, content={"status": "ok"})

    settings = get_settings()
    base_url = (settings.woocommerce_base_url or "").strip()
    webhook_secret = _secret_value(settings.woocommerce_webhook_secret)
    if not base_url or not webhook_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WooCommerce webhook is not configured",
        )
    try:
        source = get_store_source_key(base_url)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WooCommerce base URL is invalid",
        ) from error

    if not verify_webhook_signature(body, signature, webhook_secret):
        raise HTTPException(status_code=401, detail="Invalid WooCommerce webhook signature")

    topic = request.headers.get("X-WC-Webhook-Topic")
    if topic and topic != "order.created":
        raise HTTPException(status_code=400, detail="Unexpected WooCommerce webhook topic")

    try:
        payload = WooOrder.model_validate_json(body)
    except ValidationError as error:
        raise HTTPException(status_code=422, detail="Invalid WooCommerce order payload") from error

    event_metadata = {
        "body_sha256": hashlib.sha256(body).hexdigest(),
        "webhook_id": request.headers.get("X-WC-Webhook-ID", "")[:100],
        "topic": request.headers.get("X-WC-Webhook-Topic", "")[:100],
        "resource": request.headers.get("X-WC-Webhook-Resource", "")[:100],
        "event": request.headers.get("X-WC-Webhook-Event", "")[:100],
    }
    try:
        order_id, created = await receive_order(session, source, payload, event_metadata)
    except ValueError as error:
        raise HTTPException(status_code=422, detail="Invalid order amount") from error

    return JSONResponse(
        status_code=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        content={
            "order_id": str(order_id),
            "external_order_id": str(payload.id),
            "created": created,
        },
    )
