import asyncio
import base64
import hashlib
import hmac
import json
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
import pytest
from sqlalchemy import delete, func, select

import orderflow.integrations.woocommerce.router as woocommerce_router
from orderflow.main import app
from orderflow.modules.catalog.models import Product
from orderflow.modules.inventory.models import Inventory, InventoryMovement, Reservation, ReservationItem
from orderflow.modules.orders.models import ExternalOrder, Order, OrderItem
from orderflow.modules.payments.models import Payment
from orderflow.modules.inventory.service import release_order_reservation
from orderflow.shared.db.session import SessionFactory, engine


def test_webhook_reserves_automatically_and_persists_shortage(monkeypatch) -> None:
    async def scenario() -> None:
        source_url = "https://reservation-test.example"
        monkeypatch.setattr(
            woocommerce_router,
            "get_settings",
            lambda: SimpleNamespace(
                woocommerce_base_url=source_url,
                woocommerce_webhook_secret=SecretStr("webhook-test-secret"),
            ),
        )
        monkeypatch.setattr(
            woocommerce_router,
            "verify_webhook_signature",
            lambda *_args: True,
        )

        available_product = _product()
        short_product = _product()
        product_ids = [available_product.id, short_product.id]
        external_ids = [int(uuid4().int % 999_999_999) + 1 for _ in range(2)]
        order_ids: list[UUID] = []

        try:
            async with SessionFactory() as session:
                session.add_all(
                    [
                        available_product,
                        short_product,
                        Inventory(product_id=available_product.id, on_hand=3, reserved=0),
                        Inventory(product_id=short_product.id, on_hand=1, reserved=0),
                    ]
                )
                await session.commit()

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                first_payload = _payload(external_ids[0], available_product, 2)
                first_response = await _send_webhook(client, first_payload)
                assert first_response.status_code == 201
                first_order_id = UUID(first_response.json()["order_id"])
                order_ids.append(first_order_id)
                first_reservation = first_response.json()["reservation"]
                assert first_reservation["status"] == "ACTIVE"

                duplicate_response = await _send_webhook(client, first_payload)
                assert duplicate_response.status_code == 200
                assert duplicate_response.json()["reservation"]["id"] == first_reservation["id"]
                assert duplicate_response.json()["reservation"]["status"] == "ACTIVE"

                shortage_response = await _send_webhook(
                    client,
                    _payload(external_ids[1], short_product, 2),
                )
                assert shortage_response.status_code == 201
                shortage_order_id = UUID(shortage_response.json()["order_id"])
                order_ids.append(shortage_order_id)
                failed_reservation = shortage_response.json()["reservation"]
                assert failed_reservation["status"] == "FAILED"
                assert failed_reservation["failure_code"] == "OUT_OF_STOCK"
                assert failed_reservation["failure_details"][0]["available"] == 1

            async with SessionFactory() as session:
                available_inventory = await session.get(Inventory, available_product.id)
                short_inventory = await session.get(Inventory, short_product.id)
                assert available_inventory is not None and available_inventory.reserved == 2
                assert short_inventory is not None and short_inventory.reserved == 0
                assert await session.scalar(
                    select(func.count(InventoryMovement.id)).where(
                        InventoryMovement.product_id == available_product.id,
                        InventoryMovement.movement_type == "RESERVE",
                    )
                ) == 1
        finally:
            source = "woocommerce://reservation-test.example"
            async with SessionFactory() as session:
                await session.execute(
                    delete(InventoryMovement).where(
                        InventoryMovement.product_id.in_(product_ids)
                    )
                )
                await session.execute(
                    delete(ReservationItem).where(
                        ReservationItem.reservation_id.in_(
                            select(Reservation.id).where(Reservation.order_id.in_(order_ids))
                        )
                    )
                )
                await session.execute(delete(Reservation).where(Reservation.order_id.in_(order_ids)))
                await session.execute(delete(Inventory).where(Inventory.product_id.in_(product_ids)))
                await session.execute(
                    delete(ExternalOrder).where(
                        ExternalOrder.external_system == source,
                        ExternalOrder.external_order_id.in_([str(value) for value in external_ids]),
                    )
                )
                await session.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
                await session.execute(delete(Order).where(Order.id.in_(order_ids)))
                await session.execute(delete(Product).where(Product.id.in_(product_ids)))
                await session.commit()
            await engine.dispose()

    asyncio.run(scenario())


def _product() -> Product:
    return Product(
        id=uuid4(),
        sku=f"TEST-AUTO-RESERVE-{uuid4().hex[:12]}".upper(),
        name="Automatic reservation test product",
        price=Decimal("10.00"),
    )


def _payload(external_id: int, product: Product, quantity: int) -> dict[str, object]:
    line_total = product.price * quantity
    return {
        "id": external_id,
        "number": str(external_id),
        "status": "processing",
        "date_modified_gmt": "2026-12-06T10:00:00",
        "currency": "USD",
        "total": str(line_total),
        "billing": {"first_name": "Test", "last_name": "Customer"},
        "line_items": [
            {
                "product_id": external_id,
                "sku": product.sku,
                "name": product.name,
                "quantity": quantity,
                "price": str(product.price),
                "total": str(line_total),
            }
        ],
    }


async def _send_webhook(
    client: AsyncClient,
    payload: dict[str, object],
    event: str = "created",
):
    body = json.dumps(payload).encode()
    signature = base64.b64encode(
        hmac.new(b"webhook-test-secret", body, hashlib.sha256).digest()
    ).decode()
    return await client.post(
        f"/webhooks/woocommerce/order-{event}",
        content=body,
        headers={
            "X-WC-Webhook-Signature": signature,
            "X-WC-Webhook-Topic": f"order.{event}",
        },
    )


@pytest.mark.parametrize("status", ["cancelled", "failed", "refunded"])
def test_order_cancellation_releases_once_and_ignores_created_replay(monkeypatch, status) -> None:
    async def scenario(client, products) -> None:
        payload = _payload(_external_id(), products[0], 2)
        first = await _send_webhook(client, payload)
        assert first.status_code == 201
        order_id = UUID(first.json()["order_id"])
        update = _updated(payload, status, 10)
        responses = await asyncio.gather(*(
            _send_webhook(client, update, "updated") for _ in range(2)
        ))
        assert [response.status_code for response in responses] == [200, 200]
        assert all(response.json()["reservation"]["status"] == "RELEASED" for response in responses)
        replay = await _send_webhook(client, payload)
        assert replay.status_code == 200
        assert replay.json()["reservation"]["status"] == "RELEASED"
        async with SessionFactory() as session:
            inventory = await session.get(Inventory, products[0].id)
            assert (inventory.on_hand, inventory.reserved) == (5, 0)
            assert (await session.get(Order, order_id)).status == status
            assert await _movement_count(session, order_id, "RELEASE") == 1
            assert await _movement_count(session, order_id, "RESERVE") == 1

    asyncio.run(_run_lifecycle_case(monkeypatch, scenario))


def test_processing_and_on_hold_keep_stock_reserved(monkeypatch) -> None:
    async def scenario(client, products) -> None:
        payload = {**_payload(_external_id(), products[0], 2), "status": "pending"}
        first = await _send_webhook(client, payload)
        assert first.status_code == 201
        for seconds, status in [(10, "on-hold"), (20, "processing")]:
            response = await _send_webhook(client, _updated(payload, status, seconds), "updated")
            assert response.status_code == 200
            assert response.json()["reservation"]["status"] == "ACTIVE"
        async with SessionFactory() as session:
            inventory = await session.get(Inventory, products[0].id)
            assert (inventory.on_hand, inventory.reserved) == (5, 2)
            order_id = UUID(first.json()["order_id"])
            assert await _movement_count(session, order_id, "RESERVE") == 1
            assert await _movement_count(session, order_id, "PICK") == 0

    asyncio.run(_run_lifecycle_case(monkeypatch, scenario))


def test_woocommerce_cancellation_does_not_release_a_paid_order(monkeypatch) -> None:
    async def scenario(client, products) -> None:
        payload = _payload(_external_id(), products[0], 2)
        first = await _send_webhook(client, payload)
        assert first.status_code == 201
        order_id = UUID(first.json()["order_id"])
        async with SessionFactory() as session:
            session.add(
                Payment(
                    order_id=order_id,
                    provider="yookassa",
                    external_payment_id=f"paid-{uuid4().hex}",
                    status="succeeded",
                    amount=Decimal("20.00"),
                    currency="USD",
                    idempotency_key=f"paid-order-{uuid4().hex}",
                    return_url="http://localhost/",
                    confirmation_url="https://yoomoney.example/confirm",
                    is_test=True,
                )
            )
            await session.commit()

        cancellation = _updated(payload, "cancelled", 10)
        first_update = await _send_webhook(client, cancellation, "updated")
        replay = await _send_webhook(client, cancellation, "updated")
        created_replay = await _send_webhook(client, payload)
        assert first_update.status_code == 200
        assert replay.status_code == 200
        assert created_replay.status_code == 200
        assert first_update.json()["reservation"]["failure_code"] == (
            "PAYMENT_SUCCEEDED_FOR_CLOSED_ORDER"
        )
        assert created_replay.json()["reservation"]["failure_code"] == (
            "PAYMENT_SUCCEEDED_FOR_CLOSED_ORDER"
        )
        async with SessionFactory() as session:
            order = await session.get(Order, order_id)
            reservation = await session.scalar(
                select(Reservation).where(Reservation.order_id == order_id)
            )
            inventory = await session.get(Inventory, products[0].id)
            assert order is not None and order.status == "on-hold"
            assert reservation is not None and reservation.status == "ACTIVE"
            assert reservation.failure_code == "PAYMENT_SUCCEEDED_FOR_CLOSED_ORDER"
            assert inventory is not None and (inventory.on_hand, inventory.reserved) == (5, 2)
            assert await _movement_count(session, order_id, "RESERVE") == 1
            assert await _movement_count(session, order_id, "RELEASE") == 0

    asyncio.run(_run_lifecycle_case(monkeypatch, scenario))


def test_duplicate_created_event_does_not_reopen_canceled_payment_reservation(monkeypatch) -> None:
    async def scenario(client, products) -> None:
        payload = _payload(_external_id(), products[0], 2)
        first = await _send_webhook(client, payload)
        assert first.status_code == 201
        order_id = UUID(first.json()["order_id"])
        async with SessionFactory() as session:
            async with session.begin():
                order = await session.scalar(
                    select(Order).where(Order.id == order_id).with_for_update()
                )
                assert order is not None
                order.status = "pending"
                session.add(
                    Payment(
                        order_id=order_id,
                        provider="yookassa",
                        external_payment_id=f"canceled-{uuid4().hex}",
                        status="canceled",
                        amount=Decimal("20.00"),
                        currency="USD",
                        idempotency_key=f"canceled-order-{uuid4().hex}",
                        return_url="http://localhost/",
                        confirmation_url="https://yoomoney.example/confirm",
                        is_test=True,
                    )
                )
                await release_order_reservation(session, order_id)

        replay = await _send_webhook(client, payload)
        assert replay.status_code == 200
        assert replay.json()["reservation"]["status"] == "RELEASED"
        async with SessionFactory() as session:
            order = await session.get(Order, order_id)
            inventory = await session.get(Inventory, products[0].id)
            assert order is not None and order.status == "pending"
            assert inventory is not None and (inventory.on_hand, inventory.reserved) == (5, 0)
            assert await _movement_count(session, order_id, "RESERVE") == 1
            assert await _movement_count(session, order_id, "RELEASE") == 1

    asyncio.run(_run_lifecycle_case(monkeypatch, scenario))


def test_completion_consumes_all_products_once_and_refund_does_not_restock(monkeypatch) -> None:
    async def scenario(client, products) -> None:
        payload = _payload(_external_id(), products[0], 2)
        # Repeated lines for the same SKU must be summed when closing the reserve.
        payload["line_items"] += _payload(_external_id(), products[0], 1)["line_items"]
        payload["line_items"] += _payload(_external_id(), products[1], 2)["line_items"]
        payload["total"] = "50.00"
        first = await _send_webhook(client, payload)
        assert first.status_code == 201
        order_id = UUID(first.json()["order_id"])
        completed = _updated(payload, "completed", 10)
        responses = await asyncio.gather(*(
            _send_webhook(client, completed, "updated") for _ in range(2)
        ))
        assert [response.status_code for response in responses] == [200, 200]
        assert all(response.json()["reservation"]["status"] == "CONSUMED" for response in responses)
        replay = await _send_webhook(client, payload)
        assert replay.json()["reservation"]["status"] == "CONSUMED"
        refund = await _send_webhook(client, _updated(payload, "refunded", 20), "updated")
        assert refund.status_code == 200
        assert refund.json()["reservation"]["status"] == "CONSUMED"
        async with SessionFactory() as session:
            for product, remaining in [(products[0], 2), (products[1], 3)]:
                inventory = await session.get(Inventory, product.id)
                assert (inventory.on_hand, inventory.reserved) == (remaining, 0)
            movements = list(await session.scalars(
                select(InventoryMovement).where(
                    InventoryMovement.order_id == order_id,
                    InventoryMovement.movement_type == "PICK",
                )
            ))
            assert {row.product_id: row.quantity for row in movements} == {
                products[0].id: 3, products[1].id: 2,
            }
            assert await _movement_count(session, order_id, "RELEASE") == 0
            assert (await session.get(Order, order_id)).status == "refunded"

    asyncio.run(_run_lifecycle_case(monkeypatch, scenario))


def test_reopened_order_reserves_again_and_preserves_shortage(monkeypatch) -> None:
    async def scenario(client, products) -> None:
        payload = _payload(_external_id(), products[0], 2)
        first = await _send_webhook(client, payload)
        assert first.status_code == 201
        order_id = UUID(first.json()["order_id"])
        cancellation = await _send_webhook(client, _updated(payload, "cancelled", 10), "updated")
        assert cancellation.json()["reservation"]["status"] == "RELEASED"
        competitor = _payload(_external_id(), products[0], 5)
        other = await _send_webhook(client, competitor)
        assert other.json()["reservation"]["status"] == "ACTIVE"
        reopened = await _send_webhook(client, _updated(payload, "processing", 20), "updated")
        assert reopened.status_code == 200
        assert reopened.json()["reservation"]["status"] == "FAILED"
        assert reopened.json()["reservation"]["failure_code"] == "OUT_OF_STOCK"
        async with SessionFactory() as session:
            inventory = await session.get(Inventory, products[0].id)
            assert (inventory.on_hand, inventory.reserved) == (5, 5)
            assert await _movement_count(session, order_id, "RESERVE") == 1

        await _send_webhook(client, _updated(competitor, "cancelled", 30), "updated")
        retry = await _send_webhook(client, _updated(payload, "processing", 40), "updated")
        assert retry.json()["reservation"]["status"] == "ACTIVE"
        assert retry.json()["reservation"]["failure_code"] is None
        async with SessionFactory() as session:
            inventory = await session.get(Inventory, products[0].id)
            assert (inventory.on_hand, inventory.reserved) == (5, 2)
            assert await _movement_count(session, order_id, "RESERVE") == 2

    asyncio.run(_run_lifecycle_case(monkeypatch, scenario))


def test_stale_update_and_ambiguous_version_do_not_reactivate_order(monkeypatch) -> None:
    async def scenario(client, products) -> None:
        payload = _payload(_external_id(), products[0], 2)
        first = await _send_webhook(client, payload)
        cancelled = _updated(payload, "cancelled", 20)
        assert (await _send_webhook(client, cancelled, "updated")).status_code == 200
        stale = await _send_webhook(client, _updated(payload, "processing", 10), "updated")
        assert stale.status_code == 200
        assert stale.json()["ignored"] is True
        assert stale.json()["reservation"]["status"] == "RELEASED"
        collision = await _send_webhook(client, _updated(payload, "processing", 20), "updated")
        assert collision.status_code == 409
        async with SessionFactory() as session:
            inventory = await session.get(Inventory, products[0].id)
            assert (inventory.on_hand, inventory.reserved) == (5, 0)
            order_id = UUID(first.json()["order_id"])
            order = await session.get(Order, order_id)
            assert order.status == "cancelled"
            external = await session.scalar(select(ExternalOrder).where(ExternalOrder.order_id == order_id))
            assert external.external_modified_at == datetime(2026, 12, 6, 10, 0, 20, tzinfo=timezone.utc)

    asyncio.run(_run_lifecycle_case(monkeypatch, scenario))


@pytest.mark.parametrize("status, expected_reservation, on_hand", [
    ("cancelled", "RELEASED", 5),
    ("failed", "RELEASED", 5),
    ("completed", "CONSUMED", 3),
    ("checkout-draft", None, 5),
    ("custom-status", None, 5),
])
def test_update_before_creation_imports_current_state(monkeypatch, status, expected_reservation, on_hand) -> None:
    async def scenario(client, products) -> None:
        payload = _payload(_external_id(), products[0], 2)
        response = await _send_webhook(client, _updated(payload, status, 20), "updated")
        assert response.status_code == 201
        reservation = response.json()["reservation"]
        assert (reservation["status"] if reservation else None) == expected_reservation
        replay = await _send_webhook(client, payload)
        assert replay.status_code == 200
        assert replay.json()["order_id"] == response.json()["order_id"]
        async with SessionFactory() as session:
            inventory = await session.get(Inventory, products[0].id)
            assert (inventory.on_hand, inventory.reserved) == (on_hand, 0)
            assert (await session.get(Order, UUID(response.json()["order_id"]))).status == status

    asyncio.run(_run_lifecycle_case(monkeypatch, scenario))


def test_completion_cannot_consume_unavailable_stock(monkeypatch) -> None:
    async def scenario(client, products) -> None:
        payload = _payload(_external_id(), products[0], 6)
        first = await _send_webhook(client, payload)
        assert first.json()["reservation"]["status"] == "FAILED"
        completed = await _send_webhook(client, _updated(payload, "completed", 10), "updated")
        assert completed.status_code == 200
        assert completed.json()["reservation"]["status"] == "FAILED"
        assert completed.json()["reservation"]["failure_code"] == "OUT_OF_STOCK"
        async with SessionFactory() as session:
            inventory = await session.get(Inventory, products[0].id)
            assert (inventory.on_hand, inventory.reserved) == (5, 0)
            assert await _movement_count(session, UUID(first.json()["order_id"]), "PICK") == 0

    asyncio.run(_run_lifecycle_case(monkeypatch, scenario))


def test_item_changes_conflict_but_cancellation_releases_original_reserve(monkeypatch) -> None:
    async def scenario(client, products) -> None:
        payload = _payload(_external_id(), products[0], 2)
        first = await _send_webhook(client, payload)
        order_id = UUID(first.json()["order_id"])
        changed = _payload(payload["id"], products[0], 3)
        completed = await _send_webhook(client, _updated(changed, "completed", 10), "updated")
        assert completed.status_code == 409
        async with SessionFactory() as session:
            assert (await session.get(Order, order_id)).status == "processing"
            inventory = await session.get(Inventory, products[0].id)
            assert (inventory.on_hand, inventory.reserved) == (5, 2)
            assert await _movement_count(session, order_id, "PICK") == 0
        cancelled = await _send_webhook(client, _updated(changed, "cancelled", 20), "updated")
        assert cancelled.json()["reservation"]["status"] == "RELEASED"
        async with SessionFactory() as session:
            inventory = await session.get(Inventory, products[0].id)
            assert (inventory.on_hand, inventory.reserved) == (5, 0)

    asyncio.run(_run_lifecycle_case(monkeypatch, scenario))


def test_balance_conflict_rolls_back_status_and_all_stock_changes(monkeypatch) -> None:
    async def scenario(client, products) -> None:
        payload = _payload(_external_id(), products[0], 2)
        payload["line_items"] += _payload(_external_id(), products[1], 2)["line_items"]
        payload["total"] = "40.00"
        first = await _send_webhook(client, payload)
        order_id = UUID(first.json()["order_id"])
        async with SessionFactory() as session:
            # Simulate inconsistent legacy data without violating DB CHECKs.
            inventory = await session.get(Inventory, products[1].id)
            inventory.reserved = 0
            await session.commit()
        response = await _send_webhook(client, _updated(payload, "completed", 10), "updated")
        assert response.status_code == 409
        async with SessionFactory() as session:
            first_inventory = await session.get(Inventory, products[0].id)
            assert (first_inventory.on_hand, first_inventory.reserved) == (5, 2)
            assert (await session.get(Inventory, products[1].id)).on_hand == 5
            assert (await session.get(Order, order_id)).status == "processing"
            external = await session.scalar(select(ExternalOrder).where(ExternalOrder.order_id == order_id))
            assert external.external_modified_at == datetime(2026, 12, 6, 10, tzinfo=timezone.utc)
            assert await _movement_count(session, order_id, "PICK") == 0

    asyncio.run(_run_lifecycle_case(monkeypatch, scenario))


def test_concurrent_cancellation_and_completion_follow_latest_version(monkeypatch) -> None:
    async def scenario(client, products) -> None:
        payload = _payload(_external_id(), products[0], 2)
        first = await _send_webhook(client, payload)
        responses = await asyncio.gather(
            _send_webhook(client, _updated(payload, "cancelled", 10), "updated"),
            _send_webhook(client, _updated(payload, "completed", 20), "updated"),
        )
        assert [response.status_code for response in responses] == [200, 200]
        async with SessionFactory() as session:
            order_id = UUID(first.json()["order_id"])
            inventory = await session.get(Inventory, products[0].id)
            assert (inventory.on_hand, inventory.reserved) == (3, 0)
            assert (await session.get(Order, order_id)).status == "completed"
            assert await _movement_count(session, order_id, "PICK") == 1

    asyncio.run(_run_lifecycle_case(monkeypatch, scenario))


def test_update_webhook_checks_signature_topic_and_version(monkeypatch) -> None:
    async def scenario(client, products) -> None:
        payload = _updated(_payload(_external_id(), products[0], 2), "cancelled", 10)
        invalid_signature = await client.post(
            "/webhooks/woocommerce/order-updated", json=payload,
            headers={"X-WC-Webhook-Signature": "invalid", "X-WC-Webhook-Topic": "order.updated"},
        )
        assert invalid_signature.status_code == 401
        body = json.dumps(payload).encode()
        signature = base64.b64encode(hmac.new(b"webhook-test-secret", body, hashlib.sha256).digest()).decode()
        wrong_topic = await client.post(
            "/webhooks/woocommerce/order-updated", content=body,
            headers={"X-WC-Webhook-Signature": signature, "X-WC-Webhook-Topic": "order.created"},
        )
        assert wrong_topic.status_code == 400
        del payload["date_modified_gmt"]
        assert (await _send_webhook(client, payload, "updated")).status_code == 422
        probe = await client.post("/webhooks/woocommerce/order-updated", content="webhook_id=2")
        assert probe.status_code == 200

    asyncio.run(_run_lifecycle_case(monkeypatch, scenario))


def _external_id() -> int:
    return int(uuid4().int % 999_999_999) + 1


def _updated(payload: dict[str, object], status: str, seconds: int) -> dict[str, object]:
    modified = datetime(2026, 12, 6, 10) + timedelta(seconds=seconds)
    return {**payload, "status": status, "date_modified_gmt": modified.isoformat()}


async def _movement_count(session, order_id: UUID, movement_type: str) -> int:
    return await session.scalar(select(func.count(InventoryMovement.id)).where(
        InventoryMovement.order_id == order_id,
        InventoryMovement.movement_type == movement_type,
    ))


async def _run_lifecycle_case(
    monkeypatch,
    scenario: Callable[[AsyncClient, list[Product]], Awaitable[None]],
) -> None:
    host = f"lifecycle-{uuid4().hex}.example"
    source = f"woocommerce://{host}"
    monkeypatch.setattr(woocommerce_router, "get_settings", lambda: SimpleNamespace(
        woocommerce_base_url=f"https://{host}",
        woocommerce_webhook_secret=SecretStr("webhook-test-secret"),
    ))
    products = [_product(), _product()]
    product_ids = [product.id for product in products]
    try:
        async with SessionFactory() as session:
            session.add_all(products)
            await session.flush()
            session.add_all(Inventory(product_id=product.id, on_hand=5, reserved=0) for product in products)
            await session.commit()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await scenario(client, products)
    finally:
        try:
            async with SessionFactory() as session:
                order_ids = list(await session.scalars(
                    select(ExternalOrder.order_id).where(ExternalOrder.external_system == source)
                ))
                await session.execute(delete(Payment).where(Payment.order_id.in_(order_ids)))
                await session.execute(delete(InventoryMovement).where(InventoryMovement.order_id.in_(order_ids)))
                await session.execute(delete(ReservationItem).where(ReservationItem.reservation_id.in_(
                    select(Reservation.id).where(Reservation.order_id.in_(order_ids))
                )))
                await session.execute(delete(Reservation).where(Reservation.order_id.in_(order_ids)))
                await session.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
                await session.execute(delete(ExternalOrder).where(ExternalOrder.order_id.in_(order_ids)))
                await session.execute(delete(Order).where(Order.id.in_(order_ids)))
                await session.execute(delete(Inventory).where(Inventory.product_id.in_(product_ids)))
                await session.execute(delete(Product).where(Product.id.in_(product_ids)))
                await session.commit()
        finally:
            await engine.dispose()
