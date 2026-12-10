from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import quote, urlsplit

import httpx
from pydantic import ValidationError

from orderflow.integrations.yookassa.schemas import YooKassaPaymentResponse
from orderflow.shared.config import Settings


API_BASE_URL = "https://api.yookassa.ru/v3/"
_CENT = Decimal("0.01")


class YooKassaConfigurationError(Exception):
    pass


class YooKassaAPIError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        provider_code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.provider_code = provider_code


class YooKassaTimeoutError(YooKassaAPIError):
    """The request timed out, so the remote operation's outcome may be unknown."""


class YooKassaAdapter:
    def __init__(
        self,
        shop_id: str,
        secret_key: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not shop_id.strip() or not secret_key.strip():
            raise YooKassaConfigurationError(
                "YOOKASSA_SHOP_ID and YOOKASSA_SECRET_KEY must be configured"
            )

        self._shop_id = shop_id.strip()
        self._secret_key = secret_key
        self._transport = transport

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> "YooKassaAdapter":
        if not settings.yookassa_shop_id or not settings.yookassa_secret_key:
            raise YooKassaConfigurationError(
                "YOOKASSA_SHOP_ID and YOOKASSA_SECRET_KEY must be configured"
            )

        return cls(
            settings.yookassa_shop_id,
            settings.yookassa_secret_key.get_secret_value(),
            transport=transport,
        )

    async def create_payment(
        self,
        *,
        amount: Decimal,
        currency: str,
        idempotency_key: str,
        return_url: str,
        description: str,
    ) -> YooKassaPaymentResponse:
        normalized_amount = self.validate_create_payment_request(
            amount=amount,
            currency=currency,
            idempotency_key=idempotency_key,
            return_url=return_url,
        )

        return await self._request_payment(
            "POST",
            "payments",
            headers={"Idempotence-Key": idempotency_key},
            json={
                "amount": {"value": normalized_amount, "currency": currency},
                "capture": True,
                "confirmation": {"type": "redirect", "return_url": return_url},
                "description": description,
            },
        )

    @staticmethod
    def validate_create_payment_request(
        *,
        amount: Decimal,
        currency: str,
        idempotency_key: str,
        return_url: str,
    ) -> str:
        normalized_amount = YooKassaAdapter._format_amount(amount)
        YooKassaAdapter._validate_currency(currency)
        YooKassaAdapter._validate_idempotency_key(idempotency_key)
        YooKassaAdapter._validate_return_url(return_url)
        return normalized_amount

    async def get_payment(self, external_payment_id: str) -> YooKassaPaymentResponse:
        if not external_payment_id.strip():
            raise ValueError("Payment ID must not be empty")
        return await self._request_payment(
            "GET", f"payments/{quote(external_payment_id, safe='')}"
        )

    async def _request_payment(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> YooKassaPaymentResponse:
        async with httpx.AsyncClient(
            base_url=API_BASE_URL,
            auth=httpx.BasicAuth(self._shop_id, self._secret_key),
            timeout=httpx.Timeout(20.0, connect=5.0),
            transport=self._transport,
        ) as client:
            try:
                response = await client.request(method, path, **kwargs)
            except httpx.TimeoutException as error:
                raise YooKassaTimeoutError("YooKassa request timed out") from error
            except httpx.RequestError as error:
                raise YooKassaAPIError("Could not reach YooKassa API") from error

        if response.is_error:
            provider_code = self._provider_error_code(response)
            raise YooKassaAPIError(
                f"YooKassa returned HTTP {response.status_code}",
                status_code=response.status_code,
                provider_code=provider_code,
            )

        try:
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("Expected a JSON object")
            return YooKassaPaymentResponse.model_validate(payload)
        except (ValueError, ValidationError) as error:
            raise YooKassaAPIError(
                "YooKassa returned an invalid payment response",
                status_code=response.status_code,
            ) from error

    @staticmethod
    def _format_amount(amount: Decimal) -> str:
        if not amount.is_finite() or amount <= 0:
            raise ValueError("Payment amount must be a positive finite decimal")
        try:
            normalized = amount.quantize(_CENT)
        except InvalidOperation as error:
            raise ValueError("Payment amount must fit the supported precision") from error
        if normalized != amount:
            raise ValueError("Payment amount must have no more than two decimal places")
        return format(normalized, ".2f")

    @staticmethod
    def _validate_currency(currency: str) -> None:
        if (
            len(currency) != 3
            or not currency.isascii()
            or not currency.isalpha()
            or currency != currency.upper()
        ):
            raise ValueError("Currency must be a three-letter uppercase code")

    @staticmethod
    def _validate_idempotency_key(idempotency_key: str) -> None:
        if not idempotency_key.strip() or len(idempotency_key) > 64:
            raise ValueError("Idempotence-Key must contain 1 to 64 characters")

    @staticmethod
    def _validate_return_url(return_url: str) -> None:
        parsed = urlsplit(return_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Return URL must be an absolute HTTP(S) URL")

    @staticmethod
    def _provider_error_code(response: httpx.Response) -> str | None:
        try:
            payload = response.json()
        except ValueError:
            return None
        if not isinstance(payload, dict):
            return None
        code = payload.get("code")
        return code if isinstance(code, str) else None
