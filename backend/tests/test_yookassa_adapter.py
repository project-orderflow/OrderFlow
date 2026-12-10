import asyncio
import base64
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import Numeric, UniqueConstraint

from orderflow.integrations.yookassa.adapter import (
    YooKassaAPIError,
    YooKassaAdapter,
    YooKassaConfigurationError,
    YooKassaTimeoutError,
)
from orderflow.modules.payments.models import Payment
from orderflow.shared.config import Settings


def _settings(**overrides: object) -> Settings:
    return Settings(
        database_url="postgresql+asyncpg://example",
        jwt_secret_key="test-signing-secret",
        **overrides,
    )


def test_from_settings_requires_yookassa_credentials() -> None:
    settings = _settings(yookassa_shop_id=None, yookassa_secret_key=None)
    with pytest.raises(YooKassaConfigurationError, match="YOOKASSA_SHOP_ID"):
        YooKassaAdapter.from_settings(settings)


def test_create_payment_uses_basic_auth_idempotency_and_decimal_amount() -> None:
    expected_auth = "Basic " + base64.b64encode(b"shop-test:secret-test").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.scheme == "https"
        assert request.url.host == "api.yookassa.ru"
        assert request.url.path == "/v3/payments"
        assert request.headers["Authorization"] == expected_auth
        assert request.headers["Idempotence-Key"] == "request-key"
        assert request.headers["Content-Type"].startswith("application/json")
        assert request.read() == (
            b'{"amount":{"value":"100.00","currency":"RUB"},'
            b'"capture":true,"confirmation":{"type":"redirect",'
            b'"return_url":"http://localhost/return"},'
            b'"description":"OrderFlow test"}'
        )
        return httpx.Response(
            200,
            json={
                "id": "provider-payment-id",
                "status": "pending",
                "amount": {"value": "100.00", "currency": "RUB"},
                "paid": False,
                "test": True,
                "confirmation": {
                    "type": "redirect",
                    "confirmation_url": "https://yoomoney.example/confirm/test",
                },
            },
        )

    settings = _settings(
        yookassa_shop_id="shop-test",
        yookassa_secret_key="secret-test",
    )
    adapter = YooKassaAdapter.from_settings(
        settings,
        transport=httpx.MockTransport(handler),
    )

    payment = asyncio.run(
        adapter.create_payment(
            amount=Decimal("100.00"),
            currency="RUB",
            idempotency_key="request-key",
            return_url="http://localhost/return",
            description="OrderFlow test",
        )
    )

    assert payment.id == "provider-payment-id"
    assert payment.status == "pending"
    assert payment.amount.value == Decimal("100.00")
    assert payment.amount.currency == "RUB"
    assert payment.confirmation_url == "https://yoomoney.example/confirm/test"
    assert payment.test is True


def test_get_payment_requests_current_provider_state() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/v3/payments/provider-payment-id"
        return httpx.Response(
            200,
            json={
                "id": "provider-payment-id",
                "status": "succeeded",
                "amount": {"value": "25.50", "currency": "RUB"},
                "paid": True,
                "test": True,
            },
        )

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    payment = asyncio.run(adapter.get_payment("provider-payment-id"))

    assert payment.status == "succeeded"
    assert payment.amount.value == Decimal("25.50")
    assert payment.confirmation_url is None


def test_provider_error_does_not_expose_credentials() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"code": "invalid_credentials"})

    adapter = YooKassaAdapter(
        "private-shop-id",
        "private-secret-key",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(YooKassaAPIError, match="HTTP 401") as error:
        asyncio.run(adapter.get_payment("payment-id"))

    assert error.value.status_code == 401
    assert error.value.provider_code == "invalid_credentials"
    assert "private-shop-id" not in str(error.value)
    assert "private-secret-key" not in str(error.value)


def test_timeout_is_reported_as_unknown_remote_outcome() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("request timed out", request=request)

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(YooKassaTimeoutError, match="timed out") as error:
        asyncio.run(adapter.get_payment("payment-id"))

    assert "secret-test" not in str(error.value)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("amount", Decimal("1.001")),
        ("currency", "rub"),
        ("idempotency_key", "x" * 65),
        ("return_url", "javascript:alert(1)"),
    ],
)
def test_create_payment_rejects_invalid_input(field: str, value: object) -> None:
    arguments: dict[str, object] = {
        "amount": Decimal("10.00"),
        "currency": "RUB",
        "idempotency_key": "request-key",
        "return_url": "http://localhost/return",
        "description": "OrderFlow test",
    }
    arguments[field] = value
    adapter = YooKassaAdapter("shop-test", "secret-test")

    with pytest.raises(ValueError):
        asyncio.run(adapter.create_payment(**arguments))  # type: ignore[arg-type]


def test_payment_model_uses_decimal_amount_and_unique_provider_keys() -> None:
    table = Payment.__table__
    unique_constraints = {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }

    assert isinstance(table.c.amount.type, Numeric)
    assert table.c.amount.type.precision == 12
    assert table.c.amount.type.scale == 2
    assert {"order_id", "provider", "status", "currency", "idempotency_key"}.issubset(
        table.c.keys()
    )
    assert "uq_payments_provider_idempotency_key" in unique_constraints
    assert "uq_payments_provider_external_id" in unique_constraints
