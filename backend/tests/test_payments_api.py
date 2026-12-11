import asyncio
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Awaitable, Callable
from uuid import UUID, uuid4

import httpx
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

from orderflow.integrations.yookassa.adapter import YooKassaAdapter
from orderflow.main import app
from orderflow.modules.catalog.models import Product
from orderflow.modules.identity.models import RefreshToken, Role, User
from orderflow.modules.identity.security import hash_password
from orderflow.modules.inventory.models import (
    Inventory,
    InventoryMovement,
    Reservation,
    ReservationItem,
)
from orderflow.modules.orders.models import Order, OrderItem
from orderflow.modules.payments.models import Payment
from orderflow.modules.payments.router import get_yookassa_adapter
from orderflow.modules.payments.service import (
    PAYMENT_RESERVATION_TTL,
    expire_stale_payment_reservations,
)
from orderflow.shared.db.session import SessionFactory


def test_payment_creation_uses_order_total_and_replays_idempotently() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.method == "POST"
        assert request.url.path == "/v3/payments"
        assert request.headers["Idempotence-Key"] == "payment-attempt-1"
        payload = json.loads(request.content)
        assert payload["amount"] == {"value": "42.90", "currency": "RUB"}
        assert payload["confirmation"]["return_url"] == "http://localhost/"
        return _provider_payment_response()

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    async def scenario() -> None:
        email, password, user_id = await _create_test_user("ADMIN")
        order_id, product_id = await _create_order(with_active_reservation=True)
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                headers = await _login(client, email, password)
                headers["Idempotence-Key"] = "payment-attempt-1"

                first = await client.post(
                    f"/orders/{order_id}/payments",
                    headers=headers,
                    json={"amount": {"value": "0.01", "currency": "USD"}},
                )
                replay = await client.post(
                    f"/orders/{order_id}/payments",
                    headers=headers,
                )

            assert first.status_code == 201
            assert replay.status_code == 200
            assert first.json() == replay.json()
            assert first.json()["amount"] == "42.90"
            assert first.json()["currency"] == "RUB"
            assert first.json()["external_payment_id"] == "provider-payment-id"
            assert first.json()["confirmation_url"] == "https://yoomoney.example/confirm"
            assert first.json()["test"] is True
            assert calls == 1

            async with SessionFactory() as session:
                stored = await session.scalar(
                    select(Payment).where(Payment.order_id == order_id)
                )
                assert stored is not None
                assert stored.amount == Decimal("42.90")
                assert stored.currency == "RUB"
                assert stored.is_test is True
        finally:
            await _delete_test_data([order_id], product_id, user_id)

    _run_with_adapter(adapter, scenario)


def test_payment_created_as_succeeded_reconciles_order_and_reservation() -> None:
    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(
            lambda _request: _provider_payment_response(status="succeeded")
        ),
    )

    async def scenario() -> None:
        email, password, user_id = await _create_test_user("ADMIN")
        order_id, product_id = await _create_order(
            with_active_reservation=True, order_status="pending"
        )
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                headers = await _login(client, email, password)
                response = await client.post(
                    f"/orders/{order_id}/payments",
                    headers={**headers, "Idempotence-Key": "instant-success-payment"},
                )

            assert response.status_code == 201
            assert response.json()["status"] == "succeeded"
            async with SessionFactory() as session:
                order = await session.get(Order, order_id)
                reservation = await session.scalar(
                    select(Reservation).where(Reservation.order_id == order_id)
                )
                assert order is not None and order.status == "processing"
                assert reservation is not None and reservation.status == "ACTIVE"
        finally:
            await _delete_test_data([order_id], product_id, user_id)

    _run_with_adapter(adapter, scenario)


def test_payment_requires_an_active_reservation() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _provider_payment_response()

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    async def scenario() -> None:
        email, password, user_id = await _create_test_user("ADMIN")
        order_id, product_id = await _create_order(with_active_reservation=False)
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                headers = await _login(client, email, password)
                headers["Idempotence-Key"] = "payment-without-reserve"
                result = await client.post(
                    f"/orders/{order_id}/payments", headers=headers
                )

            assert result.status_code == 409
            assert calls == 0
            async with SessionFactory() as session:
                assert await session.scalar(
                    select(Payment.id).where(Payment.order_id == order_id)
                ) is None
        finally:
            await _delete_test_data([order_id], product_id, user_id)

    _run_with_adapter(adapter, scenario)


def test_warehouse_role_cannot_create_a_payment() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _provider_payment_response()

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    async def scenario() -> None:
        email, password, user_id = await _create_test_user("WAREHOUSE")
        order_id, product_id = await _create_order(with_active_reservation=True)
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                headers = await _login(client, email, password)
                headers["Idempotence-Key"] = "warehouse-payment-attempt"
                result = await client.post(
                    f"/orders/{order_id}/payments", headers=headers
                )

            assert result.status_code == 403
            assert calls == 0
        finally:
            await _delete_test_data([order_id], product_id, user_id)

    _run_with_adapter(adapter, scenario)


def test_different_key_cannot_start_a_second_pending_payment() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _provider_payment_response()

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    async def scenario() -> None:
        email, password, user_id = await _create_test_user("ADMIN")
        order_id, product_id = await _create_order(with_active_reservation=True)
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                headers = await _login(client, email, password)
                first = await client.post(
                    f"/orders/{order_id}/payments",
                    headers={**headers, "Idempotence-Key": "attempt-one"},
                )
                second = await client.post(
                    f"/orders/{order_id}/payments",
                    headers={**headers, "Idempotence-Key": "attempt-two"},
                )

            assert first.status_code == 201
            assert second.status_code == 409
            assert calls == 1
        finally:
            await _delete_test_data([order_id], product_id, user_id)

    _run_with_adapter(adapter, scenario)


def test_concurrent_payment_attempts_for_one_order_are_serialized() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _provider_payment_response()

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    async def scenario() -> None:
        email, password, user_id = await _create_test_user("ADMIN")
        order_id, product_id = await _create_order(with_active_reservation=True)
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                headers = await _login(client, email, password)

                async def create_payment(key: str) -> httpx.Response:
                    return await client.post(
                        f"/orders/{order_id}/payments",
                        headers={**headers, "Idempotence-Key": key},
                    )

                first, second = await asyncio.gather(
                    create_payment("concurrent-attempt-one"),
                    create_payment("concurrent-attempt-two"),
                )

            assert sorted((first.status_code, second.status_code)) == [201, 409]
            assert calls == 1
        finally:
            await _delete_test_data([order_id], product_id, user_id)

    _run_with_adapter(adapter, scenario)


def test_retry_after_ambiguous_provider_error_reuses_attempt_key() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.headers["Idempotence-Key"] == "retry-ambiguous-attempt"
        if calls == 1:
            return httpx.Response(500, json={"code": "internal_server_error"})
        return _provider_payment_response()

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    async def scenario() -> None:
        email, password, user_id = await _create_test_user("ADMIN")
        order_id, product_id = await _create_order(with_active_reservation=True)
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                headers = await _login(client, email, password)
                headers["Idempotence-Key"] = "retry-ambiguous-attempt"
                failed = await client.post(
                    f"/orders/{order_id}/payments", headers=headers
                )
                retry = await client.post(
                    f"/orders/{order_id}/payments", headers=headers
                )

            assert failed.status_code == 502
            assert retry.status_code == 200
            assert retry.json()["external_payment_id"] == "provider-payment-id"
            assert calls == 2
        finally:
            await _delete_test_data([order_id], product_id, user_id)

    _run_with_adapter(adapter, scenario)


def test_definitive_provider_rejection_allows_a_new_attempt_key() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(400, json={"code": "invalid_request"})
        return _provider_payment_response()

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    async def scenario() -> None:
        email, password, user_id = await _create_test_user("ADMIN")
        order_id, product_id = await _create_order(with_active_reservation=True)
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                headers = await _login(client, email, password)
                rejected = await client.post(
                    f"/orders/{order_id}/payments",
                    headers={**headers, "Idempotence-Key": "rejected-attempt"},
                )
                retried = await client.post(
                    f"/orders/{order_id}/payments",
                    headers={**headers, "Idempotence-Key": "new-attempt"},
                )

            assert rejected.status_code == 502
            assert retried.status_code == 201
            assert calls == 2
            async with SessionFactory() as session:
                statuses = set(
                    await session.scalars(
                        select(Payment.status).where(Payment.order_id == order_id)
                    )
                )
                assert statuses == {"failed", "pending"}
        finally:
            await _delete_test_data([order_id], product_id, user_id)

    _run_with_adapter(adapter, scenario)


def test_yookassa_success_webhook_verifies_provider_and_is_idempotent() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.method == "GET"
        assert request.url.path == "/v3/payments/provider-payment-id"
        return _provider_payment_response(status="succeeded")

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    async def scenario() -> None:
        order_id, product_id = await _create_order(
            with_active_reservation=True, order_status="pending"
        )
        await _seed_order_inventory(order_id, product_id)
        await _create_payment_record(order_id)
        try:
            payload = {
                "event": "payment.succeeded",
                "object": {"id": "provider-payment-id", "status": "canceled"},
            }
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                first = await client.post("/webhooks/yookassa", json=payload)
                replay = await client.post("/webhooks/yookassa", json=payload)

            assert first.status_code == 200
            assert first.json() == {"result": "updated"}
            assert replay.status_code == 200
            assert replay.json() == {"result": "already_processed"}
            assert calls == 2
            async with SessionFactory() as session:
                payment = await session.scalar(
                    select(Payment).where(Payment.order_id == order_id)
                )
                order = await session.get(Order, order_id)
                reservation = await session.scalar(
                    select(Reservation).where(Reservation.order_id == order_id)
                )
                assert payment is not None and payment.status == "succeeded"
                assert order is not None and order.status == "processing"
                assert reservation is not None and reservation.status == "ACTIVE"
                inventory = await session.get(Inventory, product_id)
                assert inventory is not None and (inventory.on_hand, inventory.reserved) == (5, 1)
                assert await _movement_count(session, order_id, "PICK") == 0
                assert await _movement_count(session, order_id, "RELEASE") == 0
        finally:
            await _delete_test_data([order_id], product_id, user_id=None)

    _run_with_adapter(adapter, scenario)


def test_yookassa_canceled_webhook_releases_reservation_once() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        return _provider_payment_response(status="canceled")

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    async def scenario() -> None:
        order_id, product_id = await _create_order(
            with_active_reservation=True, order_status="processing"
        )
        await _seed_order_inventory(order_id, product_id)
        await _create_payment_record(order_id)
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                payload = {
                    "event": "payment.canceled",
                    "object": {"id": "provider-payment-id"},
                }
                result, replay = await asyncio.gather(
                    client.post("/webhooks/yookassa", json=payload),
                    client.post("/webhooks/yookassa", json=payload),
                )

            assert result.status_code == 200
            assert replay.status_code == 200
            assert sorted([result.json()["result"], replay.json()["result"]]) == [
                "already_processed",
                "updated",
            ]
            async with SessionFactory() as session:
                payment = await session.scalar(
                    select(Payment).where(Payment.order_id == order_id)
                )
                order = await session.get(Order, order_id)
                inventory = await session.get(Inventory, product_id)
                reservation = await session.scalar(
                    select(Reservation).where(Reservation.order_id == order_id)
                )
                assert payment is not None and payment.status == "canceled"
                assert order is not None and order.status == "pending"
                assert reservation is not None and reservation.status == "RELEASED"
                assert inventory is not None and (inventory.on_hand, inventory.reserved) == (5, 0)
                assert await _movement_count(session, order_id, "RELEASE") == 1
        finally:
            await _delete_test_data([order_id], product_id, user_id=None)

    _run_with_adapter(adapter, scenario)


def test_yookassa_webhook_rejects_provider_amount_mismatch() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _provider_payment_response(status="succeeded", amount="100.00")

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    async def scenario() -> None:
        order_id, product_id = await _create_order(with_active_reservation=True)
        await _create_payment_record(order_id)
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                result = await client.post(
                    "/webhooks/yookassa",
                    json={
                        "event": "payment.succeeded",
                        "object": {"id": "provider-payment-id"},
                    },
                )

            assert result.status_code == 409
            assert calls == 1
            async with SessionFactory() as session:
                payment = await session.scalar(
                    select(Payment).where(Payment.order_id == order_id)
                )
                assert payment is not None and payment.status == "pending"
        finally:
            await _delete_test_data([order_id], product_id, user_id=None)

    _run_with_adapter(adapter, scenario)


def test_expired_payment_reservation_is_released_and_late_success_is_held() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        status = "succeeded" if calls == 3 else "pending"
        return _provider_payment_response(status=status)

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    async def scenario() -> None:
        payment_created_at = datetime.now(timezone.utc) - PAYMENT_RESERVATION_TTL - timedelta(
            seconds=2
        )
        order_id, product_id = await _create_order(
            with_active_reservation=True, order_status="pending"
        )
        await _seed_order_inventory(order_id, product_id)
        await _create_payment_record(order_id, created_at=payment_created_at)
        try:
            expired_count = await expire_stale_payment_reservations(
                SessionFactory,
                adapter,
                now=payment_created_at + PAYMENT_RESERVATION_TTL - timedelta(seconds=1),
            )
            assert expired_count == 0

            expired_count = await expire_stale_payment_reservations(
                SessionFactory,
                adapter,
                now=payment_created_at + PAYMENT_RESERVATION_TTL + timedelta(seconds=1),
            )
            assert expired_count == 1
            async with SessionFactory() as session:
                payment = await session.scalar(
                    select(Payment).where(Payment.order_id == order_id)
                )
                reservation = await session.scalar(
                    select(Reservation).where(Reservation.order_id == order_id)
                )
                inventory = await session.get(Inventory, product_id)
                assert payment is not None and payment.status == "pending"
                order = await session.get(Order, order_id)
                assert reservation is not None and reservation.status == "RELEASED"
                assert reservation.failure_code == "PAYMENT_RESERVATION_EXPIRED"
                assert order is not None and order.status == "on-hold"
                assert inventory is not None and (inventory.on_hand, inventory.reserved) == (5, 0)

            repeated_expiration_count = await expire_stale_payment_reservations(
                SessionFactory,
                adapter,
                now=payment_created_at + PAYMENT_RESERVATION_TTL + timedelta(seconds=2),
            )
            assert repeated_expiration_count == 0
            async with SessionFactory() as session:
                assert await _movement_count(session, order_id, "RELEASE") == 1

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                result = await client.post(
                    "/webhooks/yookassa",
                    json={
                        "event": "payment.succeeded",
                        "object": {"id": "provider-payment-id"},
                    },
                )

            assert result.status_code == 200
            async with SessionFactory() as session:
                payment = await session.scalar(
                    select(Payment).where(Payment.order_id == order_id)
                )
                order = await session.get(Order, order_id)
                reservation = await session.scalar(
                    select(Reservation).where(Reservation.order_id == order_id)
                )
                inventory = await session.get(Inventory, product_id)
                assert payment is not None and payment.status == "succeeded"
                assert order is not None and order.status == "on-hold"
                assert reservation is not None and reservation.status == "RELEASED"
                assert reservation.failure_code == "PAYMENT_SUCCEEDED_WITHOUT_ACTIVE_RESERVE"
                assert inventory is not None and (inventory.on_hand, inventory.reserved) == (5, 0)
                assert await _movement_count(session, order_id, "RELEASE") == 1
                assert await _movement_count(session, order_id, "PICK") == 0
                assert calls == 3
        finally:
            await _delete_test_data([order_id], product_id, user_id=None)

    _run_with_adapter(adapter, scenario)


def test_expired_failed_payment_attempt_releases_reservation_without_provider_call() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise AssertionError("A failed attempt without a provider ID must not be queried")

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    async def scenario() -> None:
        payment_created_at = datetime.now(timezone.utc) - PAYMENT_RESERVATION_TTL - timedelta(
            seconds=2
        )
        order_id, product_id = await _create_order(
            with_active_reservation=True, order_status="pending"
        )
        await _seed_order_inventory(order_id, product_id)
        await _create_payment_record(
            order_id,
            created_at=payment_created_at,
            external_payment_id=None,
            status="failed",
        )
        try:
            expired_count = await expire_stale_payment_reservations(
                SessionFactory,
                adapter,
                now=payment_created_at + PAYMENT_RESERVATION_TTL + timedelta(seconds=1),
            )

            assert expired_count == 1
            assert calls == 0
            async with SessionFactory() as session:
                payment = await session.scalar(
                    select(Payment).where(Payment.order_id == order_id)
                )
                reservation = await session.scalar(
                    select(Reservation).where(Reservation.order_id == order_id)
                )
                order = await session.get(Order, order_id)
                inventory = await session.get(Inventory, product_id)
                assert payment is not None and payment.status == "failed"
                assert reservation is not None and reservation.status == "RELEASED"
                assert reservation.failure_code == "PAYMENT_RESERVATION_EXPIRED"
                assert order is not None and order.status == "on-hold"
                assert inventory is not None and (inventory.on_hand, inventory.reserved) == (5, 0)
                assert await _movement_count(session, order_id, "RELEASE") == 1
        finally:
            await _delete_test_data([order_id], product_id, user_id=None)

    _run_with_adapter(adapter, scenario)


def test_expiration_reconciles_success_before_releasing_stock() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _provider_payment_response(status="succeeded")

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    async def scenario() -> None:
        payment_created_at = datetime.now(timezone.utc) - PAYMENT_RESERVATION_TTL - timedelta(
            seconds=2
        )
        order_id, product_id = await _create_order(
            with_active_reservation=True, order_status="pending"
        )
        await _seed_order_inventory(order_id, product_id)
        await _create_payment_record(order_id, created_at=payment_created_at)
        try:
            expired_count = await expire_stale_payment_reservations(
                SessionFactory,
                adapter,
                now=payment_created_at + PAYMENT_RESERVATION_TTL + timedelta(seconds=1),
            )

            assert expired_count == 1
            async with SessionFactory() as session:
                payment = await session.scalar(
                    select(Payment).where(Payment.order_id == order_id)
                )
                order = await session.get(Order, order_id)
                reservation = await session.scalar(
                    select(Reservation).where(Reservation.order_id == order_id)
                )
                inventory = await session.get(Inventory, product_id)
                assert payment is not None and payment.status == "succeeded"
                assert order is not None and order.status == "processing"
                assert reservation is not None and reservation.status == "ACTIVE"
                assert inventory is not None and (inventory.on_hand, inventory.reserved) == (5, 1)
                assert await _movement_count(session, order_id, "RELEASE") == 0
                assert await _movement_count(session, order_id, "PICK") == 0
        finally:
            await _delete_test_data([order_id], product_id, user_id=None)

    asyncio.run(scenario())


def test_yookassa_unsupported_webhook_event_is_ignored_without_api_call() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _provider_payment_response(status="succeeded")

    adapter = YooKassaAdapter(
        "shop-test",
        "secret-test",
        transport=httpx.MockTransport(handler),
    )

    async def scenario() -> None:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            result = await client.post(
                "/webhooks/yookassa",
                json={
                    "event": "payment.waiting_for_capture",
                    "object": {"id": "provider-payment-id"},
                },
            )

        assert result.status_code == 200
        assert result.json() == {"result": "ignored"}
        assert calls == 0

    _run_with_adapter(adapter, scenario)


def _provider_payment_response(
    *, status: str = "pending", amount: str = "42.90"
) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "provider-payment-id",
            "status": status,
            "amount": {"value": amount, "currency": "RUB"},
            "paid": status == "succeeded",
            "test": True,
            "confirmation": {
                "type": "redirect",
                "confirmation_url": "https://yoomoney.example/confirm",
            },
        },
    )


def _run_with_adapter(
    adapter: YooKassaAdapter,
    scenario: Callable[[], Awaitable[None]],
) -> None:
    previous_override = app.dependency_overrides.get(get_yookassa_adapter)
    app.dependency_overrides[get_yookassa_adapter] = lambda: adapter
    try:
        asyncio.run(scenario())
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_yookassa_adapter, None)
        else:
            app.dependency_overrides[get_yookassa_adapter] = previous_override


async def _create_test_user(role_name: str) -> tuple[str, str, int]:
    email = f"payment-{uuid4().hex}@example.test"
    password = "payment-test-password"
    async with SessionFactory() as session:
        role = await session.scalar(select(Role).where(Role.name == role_name))
        assert role is not None
        user = User(
            email=email,
            hashed_password=hash_password(password),
            role_id=role.id,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return email, password, user.id


async def _create_order(
    *, with_active_reservation: bool, order_status: str = "processing"
) -> tuple[UUID, UUID]:
    product = Product(
        id=uuid4(),
        sku=f"PAYMENT-{uuid4().hex[:12]}",
        name="Payment test product",
        price=Decimal("42.90"),
    )
    order = Order(
        id=uuid4(),
        number=f"PAY-{uuid4().hex[:12]}",
        status=order_status,
        currency="RUB",
        total=Decimal("42.90"),
    )
    order.items.append(
        OrderItem(
            product_id=product.id,
            name=product.name,
            quantity=1,
            unit_price=product.price,
            line_total=product.price,
        )
    )

    async with SessionFactory() as session:
        session.add_all([product, order])
        await session.flush()
        if with_active_reservation:
            reservation = Reservation(order_id=order.id, status="ACTIVE")
            session.add(reservation)
            await session.flush()
            session.add(
                ReservationItem(
                    reservation_id=reservation.id,
                    order_item_id=order.items[0].id,
                    product_id=product.id,
                    quantity=1,
                )
            )
        await session.commit()
    return order.id, product.id


async def _seed_order_inventory(order_id: UUID, product_id: UUID) -> None:
    async with SessionFactory() as session:
        reservation = await session.scalar(
            select(Reservation).where(Reservation.order_id == order_id)
        )
        assert reservation is not None
        session.add_all(
            [
                Inventory(product_id=product_id, on_hand=5, reserved=1),
                InventoryMovement(
                    product_id=product_id,
                    order_id=order_id,
                    reservation_id=reservation.id,
                    movement_type="RESERVE",
                    quantity=1,
                ),
            ]
        )
        await session.commit()


async def _movement_count(session, order_id: UUID, movement_type: str) -> int:
    return await session.scalar(
        select(func.count(InventoryMovement.id)).where(
            InventoryMovement.order_id == order_id,
            InventoryMovement.movement_type == movement_type,
        )
    )


async def _create_payment_record(
    order_id: UUID,
    *,
    created_at: datetime | None = None,
    external_payment_id: str | None = "provider-payment-id",
    status: str = "pending",
) -> None:
    async with SessionFactory() as session:
        payment = Payment(
            order_id=order_id,
            provider="yookassa",
            external_payment_id=external_payment_id,
            status=status,
            amount=Decimal("42.90"),
            currency="RUB",
            idempotency_key=f"webhook-test-{uuid4().hex}",
            return_url="http://localhost/",
            confirmation_url="https://yoomoney.example/confirm",
            is_test=True,
        )
        if created_at is not None:
            payment.created_at = created_at
        session.add(payment)
        await session.commit()


async def _login(client: AsyncClient, email: str, password: str) -> dict[str, str]:
    response = await client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def _delete_test_data(
    order_ids: list[UUID], product_id: UUID, user_id: int | None
) -> None:
    async with SessionFactory() as session:
        reservation_ids = select(Reservation.id).where(
            Reservation.order_id.in_(order_ids)
        )
        await session.execute(delete(Payment).where(Payment.order_id.in_(order_ids)))
        await session.execute(
            delete(InventoryMovement).where(InventoryMovement.order_id.in_(order_ids))
        )
        await session.execute(
            delete(ReservationItem).where(
                ReservationItem.reservation_id.in_(reservation_ids)
            )
        )
        await session.execute(
            delete(Reservation).where(Reservation.order_id.in_(order_ids))
        )
        await session.execute(delete(Inventory).where(Inventory.product_id == product_id))
        await session.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
        await session.execute(delete(Order).where(Order.id.in_(order_ids)))
        await session.execute(delete(Product).where(Product.id == product_id))
        if user_id is not None:
            await session.execute(
                delete(RefreshToken).where(RefreshToken.user_id == user_id)
            )
            await session.execute(delete(User).where(User.id == user_id))
        await session.commit()
