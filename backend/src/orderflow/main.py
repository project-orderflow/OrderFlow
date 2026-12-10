import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI

from orderflow.integrations.yookassa.adapter import YooKassaAdapter
from orderflow.integrations.woocommerce.router import router as woocommerce_router
from orderflow.modules.catalog.router import router as catalog_router
from orderflow.modules.identity.router import router as auth_router
from orderflow.modules.inventory.router import router as inventory_router
from orderflow.modules.orders.router import router as orders_router
from orderflow.modules.payments.router import (
    router as payments_router,
    webhook_router as payment_webhook_router,
)
from orderflow.modules.payments.service import expire_stale_payment_reservations
from orderflow.shared.config import get_settings
from orderflow.shared.db.session import SessionFactory


settings = get_settings()
logger = logging.getLogger(__name__)
PAYMENT_EXPIRATION_POLL_SECONDS = 60


async def _payment_expiration_worker() -> None:
    while True:
        try:
            secret_key = settings.yookassa_secret_key
            if (
                settings.yookassa_shop_id
                and secret_key is not None
                and secret_key.get_secret_value().strip()
            ):
                adapter = YooKassaAdapter.from_settings(settings)
                await expire_stale_payment_reservations(SessionFactory, adapter)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Payment reservation expiration sweep failed")
        await asyncio.sleep(PAYMENT_EXPIRATION_POLL_SECONDS)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    worker = asyncio.create_task(_payment_expiration_worker())
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


app = FastAPI(
    title="OrderFlow API",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(auth_router)
app.include_router(catalog_router)
app.include_router(inventory_router)
app.include_router(orders_router)
app.include_router(payments_router)
app.include_router(payment_webhook_router)
app.include_router(woocommerce_router)


@app.get("/")
async def root() -> dict[str, str]:
    return {
        "message": "OrderFlow API",
        "enviroment": settings.environment,
    }


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/system/info")
async def system_info() -> dict[str, str]:
    return {
        "name": settings.app_name,
        "version": app.version,
        "environment": settings.environment,
    }
