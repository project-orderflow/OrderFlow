from decimal import Decimal

from pydantic import BaseModel


class YooKassaAmount(BaseModel):
    value: Decimal
    currency: str


class YooKassaConfirmation(BaseModel):
    confirmation_url: str | None = None


class YooKassaPaymentResponse(BaseModel):
    id: str
    status: str
    amount: YooKassaAmount
    paid: bool = False
    test: bool = False
    confirmation: YooKassaConfirmation | None = None

    @property
    def confirmation_url(self) -> str | None:
        if self.confirmation is None:
            return None
        return self.confirmation.confirmation_url
