import hashlib
import json
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import SecretStr, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from orderflow.integrations.woocommerce.adapter import (
    WooCommerceAPIError,
    WooCommerceAdapter,
    get_store_source_key,
)
from orderflow.integrations.woocommerce.schemas import WooOrder, WooOrderUpdate
from orderflow.integrations.woocommerce.security import verify_webhook_signature
from orderflow.integrations.woocommerce.service import (
    WooCommerceOrderConflictError,
    WooCommerceSyncConflictError,
    process_order_event,
    sync_products,
)
from orderflow.modules.identity.dependencies import require_roles
from orderflow.modules.inventory.service import InventoryBalanceError, OrderNotFoundError
from orderflow.shared.config import get_settings
from orderflow.shared.db.session import get_db_session


router = APIRouter(tags=["woocommerce"])
admin_access = require_roles("ADMIN")
logger = logging.getLogger(__name__)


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


@router.post("/integrations/woocommerce/sync/products")
async def post_sync_products(
    session: AsyncSession = Depends(get_db_session),
    _: object = Depends(admin_access),
) -> dict[str, object]:
    adapter = get_woocommerce_adapter()
    source = get_store_source_key(adapter.base_url)
    try:
        products = await adapter.fetch_products()
        counts = await sync_products(session, source, products)
    except WooCommerceAPIError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    except WooCommerceSyncConflictError as error:
        raise HTTPException(
            status_code=409,
            detail="WooCommerce products conflict with the local catalog",
        ) from error

    return {"source": source, **counts}


@router.post("/webhooks/woocommerce/order-created")
async def post_order_created_webhook(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> JSONResponse:
    return await _handle_order_webhook(request, session, topic="order.created")


@router.post("/webhooks/woocommerce/order-updated")
async def post_order_updated_webhook(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> JSONResponse:
    return await _handle_order_webhook(request, session, topic="order.updated")


async def _handle_order_webhook(
    request: Request,
    session: AsyncSession,
    *,
    topic: str,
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

    received_topic = request.headers.get("X-WC-Webhook-Topic")
    if received_topic and received_topic != topic:
        raise HTTPException(status_code=400, detail="Unexpected WooCommerce webhook topic")

    try:
        schema = WooOrderUpdate if topic == "order.updated" else WooOrder
        payload = schema.model_validate_json(body)
    except ValidationError as error:
        try:
            document = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload_keys: list[str] = []
            upstream_error_code = None
            upstream_status = None
        else:
            payload_keys = sorted(document) if isinstance(document, dict) else [type(document).__name__]
            error_data = document.get("data") if isinstance(document, dict) else None
            upstream_error_code = document.get("code") if isinstance(document, dict) else None
            upstream_status = error_data.get("status") if isinstance(error_data, dict) else None
        logger.warning(
            "Rejected WooCommerce %s payload; top-level keys: %s; upstream error code/status: %s/%s; validation errors: %s",
            topic,
            payload_keys,
            upstream_error_code,
            upstream_status,
            [
                {"loc": list(issue["loc"]), "type": issue["type"]}
                for issue in error.errors(include_input=False)
            ],
        )
        raise HTTPException(status_code=422, detail="Invalid WooCommerce order payload") from error

    event_metadata = {
        "body_sha256": hashlib.sha256(body).hexdigest(),
        "webhook_id": request.headers.get("X-WC-Webhook-ID", "")[:100],
        "topic": request.headers.get("X-WC-Webhook-Topic", "")[:100],
        "resource": request.headers.get("X-WC-Webhook-Resource", "")[:100],
        "event": request.headers.get("X-WC-Webhook-Event", "")[:100],
    }
    try:
        result = await process_order_event(
            session, source, payload, event_metadata, is_update=topic == "order.updated"
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail="Invalid order amount") from error
    except WooCommerceOrderConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except InventoryBalanceError as error:
        raise HTTPException(status_code=409, detail="Inventory balance conflicts with reservation") from error
    except OrderNotFoundError as error:
        raise HTTPException(status_code=404, detail="Imported order not found") from error

    reservation = result.reservation
    return JSONResponse(
        status_code=status.HTTP_201_CREATED if result.created else status.HTTP_200_OK,
        content={
            "order_id": str(result.order_id),
            "external_order_id": str(payload.id),
            "created": result.created,
            "ignored": result.ignored,
            "reservation": {
                "id": str(reservation.id),
                "status": reservation.status,
                "failure_code": reservation.failure_code,
                "failure_details": reservation.failure_details,
                "items": [item.model_dump(mode="json") for item in reservation.items],
            } if reservation is not None else None,
        },
    )
