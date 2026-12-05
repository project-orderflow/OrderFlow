import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from orderflow.main import app
from orderflow.modules.identity.models import RefreshToken, Role, User
from orderflow.modules.identity.security import hash_password
from orderflow.modules.orders.models import ExternalOrder, Order, OrderItem
from orderflow.shared.db.session import SessionFactory, engine


def test_orders_api_lists_filters_paginates_and_returns_details() -> None:
    async def scenario() -> None:
        email, password, user_id = await _create_test_user()
        order_ids = [uuid4(), uuid4()]
        source = f"woocommerce://{uuid4().hex}.example"
        test_status = f"test-{uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        try:
            await _create_test_orders(order_ids, source, now, test_status)
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                unauthenticated_response = await client.get("/orders")
                assert unauthenticated_response.status_code == 401

                login_response = await client.post(
                    "/auth/login",
                    json={"email": email, "password": password},
                )
                assert login_response.status_code == 200
                headers = {
                    "Authorization": f"Bearer {login_response.json()['access_token']}"
                }

                first_page = await client.get(
                    f"/orders?status={test_status}&page=1&page_size=1",
                    headers=headers,
                )
                assert first_page.status_code == 200
                assert len(first_page.json()) == 1
                assert first_page.json()[0]["id"] == str(order_ids[0])
                assert first_page.json()[0]["source"] == "woocommerce"
                assert first_page.headers["X-Total-Count"] == "2"

                second_page = await client.get(
                    f"/orders?status={test_status}&page=2&page_size=1",
                    headers=headers,
                )
                assert second_page.status_code == 200
                assert second_page.json()[0]["id"] == str(order_ids[1])

                filtered = await client.get(
                    f"/orders?status={test_status}",
                    headers=headers,
                )
                assert filtered.status_code == 200
                assert [order["status"] for order in filtered.json()] == [test_status] * 2

                detail = await client.get(f"/orders/{order_ids[0]}", headers=headers)
                assert detail.status_code == 200
                assert detail.json()["customer"] == {
                    "name": "Test Customer",
                    "email": "customer@example.test",
                    "phone": None,
                }
                assert detail.json()["external_id"] == "woocommerce-1001"
                assert detail.json()["items"] == [
                    {
                        "id": detail.json()["items"][0]["id"],
                        "name": "Test item",
                        "sku": "TEST-ORDER-SKU",
                        "quantity": 2,
                        "reserved_quantity": None,
                        "unit_price": 12.5,
                        "total": 25.0,
                    }
                ]

                missing_order = await client.get(f"/orders/{uuid4()}", headers=headers)
                assert missing_order.status_code == 404

                invalid_page = await client.get("/orders?page=0", headers=headers)
                assert invalid_page.status_code == 422
        finally:
            await _delete_test_data(order_ids, user_id)
            await engine.dispose()

    asyncio.run(scenario())


async def _create_test_user() -> tuple[str, str, int]:
    email = f"orders-{uuid4().hex}@example.test"
    password = "correct-horse-battery-staple"
    async with SessionFactory() as session:
        role = await session.scalar(select(Role).where(Role.name == "ADMIN"))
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


async def _create_test_orders(
    order_ids: list[UUID],
    source: str,
    now: datetime,
    test_status: str,
) -> None:
    async with SessionFactory() as session:
        for index, order_id in enumerate(order_ids):
            external_id = f"woocommerce-100{index + 1}"
            order = Order(
                id=order_id,
                number=str(1001 + index),
                status=test_status,
                currency="USD",
                total=Decimal("25.00"),
                customer_name="Test Customer",
                customer_email="customer@example.test",
                created_at=now - timedelta(minutes=index),
                external_order=ExternalOrder(
                    external_system=source,
                    external_order_id=external_id,
                    raw_event_metadata={"test": True},
                ),
            )
            if index == 0:
                order.items.append(
                    OrderItem(
                        external_product_id="product-1",
                        external_sku="TEST-ORDER-SKU",
                        name="Test item",
                        quantity=2,
                        unit_price=Decimal("12.50"),
                        line_total=Decimal("25.00"),
                    )
                )
            session.add(order)
        await session.commit()


async def _delete_test_data(order_ids: list[UUID], user_id: int) -> None:
    async with SessionFactory() as session:
        await session.execute(delete(RefreshToken).where(RefreshToken.user_id == user_id))
        await session.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
        await session.execute(delete(ExternalOrder).where(ExternalOrder.order_id.in_(order_ids)))
        await session.execute(delete(Order).where(Order.id.in_(order_ids)))
        await session.execute(delete(User).where(User.id == user_id))
        await session.commit()
