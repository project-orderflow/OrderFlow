import asyncio
from decimal import Decimal
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

from orderflow.main import app
from orderflow.modules.catalog.models import Product
from orderflow.modules.identity.models import RefreshToken, Role, User
from orderflow.modules.identity.security import hash_password
from orderflow.modules.inventory.models import Inventory, InventoryMovement
from orderflow.shared.db.session import SessionFactory, engine


def test_inventory_listing_and_receiving_api() -> None:
    async def scenario() -> None:
        sku = f"TEST-INVENTORY-API-{uuid4().hex[:12]}"
        warehouse_email, warehouse_password, warehouse_id = await _create_user("WAREHOUSE")
        operator_email, operator_password, operator_id = await _create_user("OPERATOR")
        async with SessionFactory() as session:
            product = Product(sku=sku, name="API inventory product", price=Decimal("10.00"))
            session.add(product)
            await session.commit()
            await session.refresh(product)
            product_id = product.id

        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                unauthorized = await client.get("/inventory")
                assert unauthorized.status_code == 401

                warehouse_headers = await _login(client, warehouse_email, warehouse_password)
                operator_headers = await _login(client, operator_email, operator_password)

                listing = await client.get("/inventory", headers=warehouse_headers)
                assert listing.status_code == 200
                item = next(row for row in listing.json() if row["product_id"] == str(product_id))
                assert item["sku"] == sku
                assert item["on_hand"] == 0
                assert item["reserved"] == 0
                assert item["available"] == 0
                assert item["updated_at"] is None

                forbidden = await client.post(
                    f"/inventory/{product_id}/receive",
                    headers=operator_headers,
                    json={"quantity": 1},
                )
                assert forbidden.status_code == 403

                forbidden_sku_receipt = await client.post(
                    "/inventory/receipts",
                    headers=operator_headers,
                    json={"sku": sku, "quantity": 1},
                )
                assert forbidden_sku_receipt.status_code == 403

                zero_quantity = await client.post(
                    "/inventory/receipts",
                    headers=warehouse_headers,
                    json={"sku": sku, "quantity": 0},
                )
                assert zero_quantity.status_code == 422

                decimal_quantity = await client.post(
                    f"/inventory/{product_id}/receive",
                    headers=warehouse_headers,
                    json={"quantity": 1.5},
                )
                assert decimal_quantity.status_code == 422

                first_receipt = await client.post(
                    "/inventory/receipts",
                    headers=warehouse_headers,
                    json={"sku": f" {sku} ", "quantity": 3},
                )
                assert first_receipt.status_code == 200
                assert first_receipt.json()["product_id"] == str(product_id)
                assert first_receipt.json()["sku"] == sku
                assert first_receipt.json()["received_quantity"] == 3
                assert first_receipt.json()["on_hand"] == 3
                assert first_receipt.json()["available"] == 3
                assert first_receipt.json()["movement_id"]

                second_receipt = await client.post(
                    f"/inventory/{product_id}/receive",
                    headers=warehouse_headers,
                    json={"quantity": 2},
                )
                assert second_receipt.status_code == 200
                assert second_receipt.json()["on_hand"] == 5
                assert second_receipt.json()["available"] == 5

                missing_product = await client.post(
                    f"/inventory/{uuid4()}/receive",
                    headers=warehouse_headers,
                    json={"quantity": 1},
                )
                assert missing_product.status_code == 404

                missing_sku = await client.post(
                    "/inventory/receipts",
                    headers=warehouse_headers,
                    json={"sku": f"MISSING-{uuid4().hex}", "quantity": 1},
                )
                assert missing_sku.status_code == 404

            async with SessionFactory() as session:
                inventory = await session.get(Inventory, product_id)
                movement_count = await session.scalar(
                    select(func.count(InventoryMovement.id)).where(
                        InventoryMovement.product_id == product_id
                    )
                )
                assert inventory is not None
                assert inventory.on_hand == 5
                assert inventory.reserved == 0
                assert movement_count == 2
        finally:
            async with SessionFactory() as session:
                await session.execute(
                    delete(RefreshToken).where(
                        RefreshToken.user_id.in_([warehouse_id, operator_id])
                    )
                )
                await session.execute(
                    delete(User).where(User.id.in_([warehouse_id, operator_id]))
                )
                await session.execute(
                    delete(InventoryMovement).where(InventoryMovement.product_id == product_id)
                )
                await session.execute(delete(Inventory).where(Inventory.product_id == product_id))
                await session.execute(delete(Product).where(Product.id == product_id))
                await session.commit()
            await engine.dispose()

    asyncio.run(scenario())


async def _create_user(role_name: str) -> tuple[str, str, int]:
    email = f"inventory-{role_name.lower()}-{uuid4().hex}@example.test"
    password = "correct-horse-battery-staple"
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


async def _login(client: AsyncClient, email: str, password: str) -> dict[str, str]:
    response = await client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}
