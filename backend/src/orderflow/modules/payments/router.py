from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from orderflow.integrations.yookassa.adapter import (
    YooKassaAdapter,
    YooKassaAPIError,
    YooKassaConfigurationError,
    YooKassaTimeoutError,
)
from orderflow.modules.identity.dependencies import require_roles
from orderflow.modules.payments.schemas import (
    PaymentResponse,
    YooKassaWebhookRequest,
    YooKassaWebhookResponse,
)
from orderflow.modules.payments.service import (
    InvalidPaymentIdempotencyKeyError,
    PaymentConflictError,
    PaymentOrderNotFoundError,
    PaymentProviderResponseError,
    PaymentReservationRequiredError,
    PaymentWebhookMismatchError,
    create_order_payment,
    process_yookassa_webhook,
)
from orderflow.shared.config import get_settings
from orderflow.shared.db.session import get_db_session


router = APIRouter(prefix="/orders", tags=["payments"])
webhook_router = APIRouter(prefix="/webhooks", tags=["payment-webhooks"])
create_payment_access = require_roles("ADMIN", "OPERATOR")


def get_yookassa_adapter() -> YooKassaAdapter:
    try:
        return YooKassaAdapter.from_settings(get_settings())
    except YooKassaConfigurationError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="YooKassa is not configured",
        ) from error


@router.post(
    "/{order_id}/payments",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_payment_for_order(
    order_id: UUID,
    response: Response,
    idempotency_key: str = Header(
        alias="Idempotence-Key",
        min_length=1,
        max_length=64,
    ),
    session: AsyncSession = Depends(get_db_session),
    _: object = Depends(create_payment_access),
    adapter: YooKassaAdapter = Depends(get_yookassa_adapter),
) -> PaymentResponse:
    settings = get_settings()
    try:
        payment, created = await create_order_payment(
            session,
            adapter,
            order_id=order_id,
            idempotency_key=idempotency_key,
            return_url=settings.yookassa_return_url,
        )
    except PaymentOrderNotFoundError as error:
        raise HTTPException(status_code=404, detail="Order not found") from error
    except PaymentReservationRequiredError as error:
        raise HTTPException(
            status_code=409,
            detail="Order must have an active stock reservation before payment",
        ) from error
    except InvalidPaymentIdempotencyKeyError as error:
        raise HTTPException(
            status_code=422,
            detail="Idempotence-Key must contain 1 to 64 non-whitespace characters",
        ) from error
    except PaymentConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except YooKassaConfigurationError as error:
        raise HTTPException(
            status_code=503,
            detail="YooKassa is not configured",
        ) from error
    except YooKassaTimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail="YooKassa request timed out; retry with the same Idempotence-Key",
        ) from error
    except (YooKassaAPIError, PaymentProviderResponseError) as error:
        raise HTTPException(
            status_code=502,
            detail="YooKassa could not create a valid payment response",
        ) from error

    if not created:
        response.status_code = status.HTTP_200_OK
    return PaymentResponse.from_payment(payment)


@webhook_router.post(
    "/yookassa",
    response_model=YooKassaWebhookResponse,
)
async def receive_yookassa_webhook(
    payload: YooKassaWebhookRequest,
    session: AsyncSession = Depends(get_db_session),
    adapter: YooKassaAdapter = Depends(get_yookassa_adapter),
) -> YooKassaWebhookResponse:
    try:
        result = await process_yookassa_webhook(
            session,
            adapter,
            event=payload.event,
            external_payment_id=payload.object.id,
        )
    except PaymentWebhookMismatchError as error:
        raise HTTPException(
            status_code=409,
            detail="YooKassa payment data does not match the stored payment",
        ) from error
    except YooKassaTimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail="Could not verify YooKassa webhook before timeout",
        ) from error
    except YooKassaAPIError as error:
        if error.status_code == 404:
            return YooKassaWebhookResponse(result="ignored")
        raise HTTPException(
            status_code=502,
            detail="Could not verify YooKassa webhook",
        ) from error

    return YooKassaWebhookResponse(result=result)
