from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from orderflow.modules.payments.models import Payment


class PaymentResponse(BaseModel):
    id: UUID
    order_id: UUID
    provider: str
    external_payment_id: str
    status: str
    amount: Decimal
    currency: str
    confirmation_url: str | None
    test: bool
    created_at: datetime

    @classmethod
    def from_payment(cls, payment: Payment) -> "PaymentResponse":
        if payment.external_payment_id is None:
            raise ValueError("A payment response requires an external payment ID")
        return cls(
            id=payment.id,
            order_id=payment.order_id,
            provider=payment.provider,
            external_payment_id=payment.external_payment_id,
            status=payment.status,
            amount=payment.amount,
            currency=payment.currency,
            confirmation_url=payment.confirmation_url,
            test=payment.is_test,
            created_at=payment.created_at,
        )


class YooKassaWebhookObject(BaseModel):
    id: str = Field(min_length=1, max_length=100)


class YooKassaWebhookRequest(BaseModel):
    event: str = Field(min_length=1, max_length=100)
    object: YooKassaWebhookObject


class YooKassaWebhookResponse(BaseModel):
    result: Literal["updated", "already_processed", "ignored"]
