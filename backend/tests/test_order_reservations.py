import asyncio
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select

from orderflow.modules.catalog.models import Product
from orderflow.modules.inventory.models import Inventory, InventoryMovement, Reservation, ReservationItem
from orderflow.modules.inventory.service import (
    OrderNotFoundError,
    receive_inventory,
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


def test_concurrent_receipt_and_reservation_keep_balances_and_ledger_consistent() -> None:
    async def scenario() -> None:
        product = _product()
        order = _order([(product, 4)])
        try:
            await _save_setup([product], [order], {product.id: 0})
            async with SessionFactory() as session:
                initial_receipt = await receive_inventory(session, product.id, 10)
                assert initial_receipt is not None

            async def receive() -> int:
                async with SessionFactory() as session:
                    result = await receive_inventory(session, product.id, 5)
                    assert result is not None
                    return result.received_quantity

            async def reserve() -> str:
                async with SessionFactory() as session:
                    result = await reserve_order(session, order.id)
                    return result.status

            received_quantity, reservation_status = await asyncio.gather(receive(), reserve())
            assert received_quantity == 5
            assert reservation_status == "ACTIVE"

            async with SessionFactory() as session:
                inventory = await session.get(Inventory, product.id)
                assert inventory is not None
                assert inventory.on_hand == 15
                assert inventory.reserved == 4
                assert inventory.on_hand - inventory.reserved == 11

                movement_rows = await session.execute(
                    select(
                        InventoryMovement.movement_type,
                        func.sum(InventoryMovement.quantity),
                    )
                    .where(InventoryMovement.product_id == product.id)
                    .group_by(InventoryMovement.movement_type)
                )
                movement_totals = dict(movement_rows.all())
                assert movement_totals == {"RECEIVE": 15, "RESERVE": 4}
        finally:
            await _cleanup([product], [order])

    asyncio.run(scenario())


def test_varied_orders_reserve_exact_stock_and_ledger_matches_balances() -> None:
    async def scenario() -> None:
        product = _product()
        orders = [_order([(product, quantity)]) for quantity in (10, 20, 30, 40)]
        shortage_order = _order([(product, 1)])
        all_orders = [*orders, shortage_order]
        try:
            await _save_setup([product], orders, {product.id: 0})
            await _save_setup([], [shortage_order], {})
            async with SessionFactory() as session:
                initial_receipt = await receive_inventory(session, product.id, 100)
                assert initial_receipt is not None

            async def reserve(order_id: UUID) -> str:
                async with SessionFactory() as session:
                    result = await reserve_order(session, order_id)
                    return result.status

            statuses = await asyncio.gather(*(reserve(order.id) for order in orders))
            assert statuses == ["ACTIVE"] * 4

            async with SessionFactory() as session:
                inventory = await session.get(Inventory, product.id)
                assert inventory is not None
                assert inventory.on_hand == 100
                assert inventory.reserved == 100
                assert inventory.on_hand - inventory.reserved == 0

                movement_rows = await session.execute(
                    select(
                        InventoryMovement.movement_type,
                        func.sum(InventoryMovement.quantity),
                    )
                    .where(InventoryMovement.product_id == product.id)
                    .group_by(InventoryMovement.movement_type)
                )
                movement_totals = dict(movement_rows.all())
                assert movement_totals == {"RECEIVE": 100, "RESERVE": 100}

            async with SessionFactory() as session:
                shortage = await reserve_order(session, shortage_order.id)
                assert shortage.status == "FAILED"
                assert shortage.failure_code == "OUT_OF_STOCK"

            async with SessionFactory() as session:
                assert await session.scalar(
                    select(func.count(InventoryMovement.id)).where(
                        InventoryMovement.order_id == shortage_order.id
                    )
                ) == 0
                inventory = await session.get(Inventory, product.id)
                assert inventory is not None
                assert (inventory.on_hand, inventory.reserved) == (100, 100)
        finally:
            await _cleanup([product], all_orders)

    asyncio.run(scenario())


def test_failure_after_stock_changes_rolls_back_reservation_and_ledger() -> None:
    async def scenario() -> None:
        product = _product()
        order = _order([(product, 2)])
        try:
            await _save_setup([product], [order], {product.id: 0})
            async with SessionFactory() as session:
                initial_receipt = await receive_inventory(session, product.id, 5)
                assert initial_receipt is not None

            async with SessionFactory() as session:
                original_flush = session.flush

                async def fail_after_reservation_changes(*args, **kwargs):
                    has_reservation_items = any(
                        isinstance(record, ReservationItem) for record in session.new
                    )
                    has_movements = any(
                        isinstance(record, InventoryMovement) for record in session.new
                    )
                    has_inventory_changes = any(
                        isinstance(record, Inventory) for record in session.dirty
                    )
                    if has_reservation_items and has_movements and has_inventory_changes:
                        raise RuntimeError("simulated failure before transaction commit")
                    await original_flush(*args, **kwargs)

                session.flush = fail_after_reservation_changes
                try:
                    await reserve_order(session, order.id)
                except RuntimeError as error:
                    assert str(error) == "simulated failure before transaction commit"
                else:
                    raise AssertionError("Expected the reservation transaction to fail")

            async with SessionFactory() as session:
                inventory = await session.get(Inventory, product.id)
                assert inventory is not None
                assert (inventory.on_hand, inventory.reserved) == (5, 0)
                assert await session.scalar(
                    select(func.count(Reservation.id)).where(Reservation.order_id == order.id)
                ) == 0
                movement_rows = list(
                    await session.scalars(
                        select(InventoryMovement).where(
                            InventoryMovement.product_id == product.id
                        )
                    )
                )
                assert [
                    (movement.movement_type, movement.quantity)
                    for movement in movement_rows
                ] == [("RECEIVE", 5)]
        finally:
            await _cleanup([product], [order])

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
