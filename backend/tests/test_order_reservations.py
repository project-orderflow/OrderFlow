import asyncio
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select

from orderflow.modules.catalog.models import Product
from orderflow.modules.inventory.models import Inventory, InventoryMovement, Reservation, ReservationItem
from orderflow.modules.inventory.service import (
    OrderNotFoundError,
    reserve_order,
)
from orderflow.modules.orders.models import Order, OrderItem
from orderflow.shared.db.session import SessionFactory, engine


def test_reserve_order_is_idempotent_for_an_active_reservation() -> None:
    async def scenario() -> None:
        product = _product()
        order = _order([(product, 2)])
        try:
            await _save_setup([product], [order], {product.id: 5})
            async with SessionFactory() as session:
                first = await reserve_order(session, order.id)
            async with SessionFactory() as session:
                retry = await reserve_order(session, order.id)

            assert first.created is True
            assert retry.created is False
            assert first.id == retry.id
            assert retry.items[0].quantity == 2

            async with SessionFactory() as session:
                inventory = await session.get(Inventory, product.id)
                movement_count = await session.scalar(
                    select(func.count(InventoryMovement.id)).where(
                        InventoryMovement.order_id == order.id
                    )
                )
                assert inventory is not None
                assert inventory.reserved == 2
                assert movement_count == 1
        finally:
            await _cleanup([product], [order])

    asyncio.run(scenario())


def test_reserve_order_rolls_back_every_item_when_stock_is_short() -> None:
    async def scenario() -> None:
        first_product = _product()
        second_product = _product()
        order = _order([(first_product, 2), (second_product, 3)])
        try:
            await _save_setup(
                [first_product, second_product],
                [order],
                {first_product.id: 10, second_product.id: 2},
            )
            async with SessionFactory() as session:
                result = await reserve_order(session, order.id)
                assert result.status == "FAILED"
                assert result.failure_code == "OUT_OF_STOCK"
                assert result.failure_details is not None
                assert result.failure_details[0]["requested"] == 3
                assert result.failure_details[0]["available"] == 2

            async with SessionFactory() as session:
                inventories = await session.scalars(
                    select(Inventory).where(
                        Inventory.product_id.in_([first_product.id, second_product.id])
                    )
                )
                assert {item.reserved for item in inventories} == {0}
                assert await session.scalar(
                    select(func.count(Reservation.id)).where(Reservation.order_id == order.id)
                ) == 1
                assert await session.scalar(
                    select(func.count(InventoryMovement.id)).where(
                        InventoryMovement.order_id == order.id
                    )
                ) == 0
        finally:
            await _cleanup([first_product, second_product], [order])

    asyncio.run(scenario())


def test_only_one_of_fifty_orders_can_reserve_the_last_unit() -> None:
    async def scenario() -> None:
        product = _product()
        orders = [_order([(product, 1)]) for _ in range(50)]
        try:
            await _save_setup([product], orders, {product.id: 1})

            async def attempt(order_id: UUID) -> str:
                async with SessionFactory() as session:
                    result = await reserve_order(session, order_id)
                    return result.status.lower()

            results = await asyncio.gather(*(attempt(order.id) for order in orders))
            assert results.count("active") == 1
            assert results.count("failed") == 49

            async with SessionFactory() as session:
                inventory = await session.get(Inventory, product.id)
                assert inventory is not None
                assert inventory.on_hand == 1
                assert inventory.reserved == 1
                assert inventory.on_hand - inventory.reserved == 0
                assert await session.scalar(
                    select(func.count(InventoryMovement.id)).where(
                        InventoryMovement.product_id == product.id,
                        InventoryMovement.movement_type == "RESERVE",
                    )
                ) == 1
        finally:
            await _cleanup([product], orders)

    asyncio.run(scenario())


def test_reserve_order_rejects_unknown_order() -> None:
    async def scenario() -> None:
        try:
            async with SessionFactory() as session:
                await reserve_order(session, uuid4())
        except OrderNotFoundError:
            pass
        else:
            raise AssertionError("Expected OrderNotFoundError")
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def _product() -> Product:
    return Product(
        id=uuid4(),
        sku=f"TEST-RESERVE-{uuid4().hex[:12]}",
        name="Reservation test product",
        price=Decimal("10.00"),
    )


def _order(items: list[tuple[Product, int]]) -> Order:
    order = Order(
        id=uuid4(),
        number=f"TEST-{uuid4().hex[:12]}",
        status="processing",
        currency="USD",
        total=sum((product.price * quantity for product, quantity in items), Decimal("0.00")),
    )
    for product, quantity in items:
        order.items.append(
            OrderItem(
                product_id=product.id,
                name=product.name,
                external_sku=product.sku,
                quantity=quantity,
                unit_price=product.price,
                line_total=product.price * quantity,
            )
        )
    return order


async def _save_setup(
    products: list[Product],
    orders: list[Order],
    stock: dict[UUID, int],
) -> None:
    async with SessionFactory() as session:
        session.add_all(products + orders)
        await session.flush()
        session.add_all(
            Inventory(product_id=product_id, on_hand=quantity, reserved=0)
            for product_id, quantity in stock.items()
        )
        await session.commit()


async def _cleanup(products: list[Product], orders: list[Order]) -> None:
    product_ids = [product.id for product in products]
    order_ids = [order.id for order in orders]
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
        await session.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
        await session.execute(delete(Order).where(Order.id.in_(order_ids)))
        await session.execute(delete(Product).where(Product.id.in_(product_ids)))
        await session.commit()
    await engine.dispose()
