import asyncio
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from orderflow.modules.catalog.models import Product
from orderflow.modules.inventory.models import (
    Inventory,
    InventoryMovement,
    Reservation,
    ReservationItem,
)
from orderflow.modules.orders.models import Order, OrderItem
from orderflow.shared.db.session import SessionFactory, engine


def test_inventory_reservation_and_movement_constraints() -> None:
    async def scenario() -> None:
        products = [
            Product(
                id=uuid4(),
                sku=f"TEST-INVENTORY-{uuid4().hex[:12]}",
                name="Inventory test product",
                price=Decimal("10.00"),
            )
            for _ in range(4)
        ]
        order = Order(
            number=f"TEST-{uuid4().hex[:12]}",
            status="processing",
            currency="USD",
            total=Decimal("20.00"),
        )
        order.items.append(
            OrderItem(
                product_id=products[0].id,
                name="Inventory test order item",
                quantity=2,
                unit_price=Decimal("10.00"),
                line_total=Decimal("20.00"),
            )
        )

        try:
            async with SessionFactory() as session:
                session.add_all([*products, order])
                await session.flush()
                order_item = order.items[0]

                valid_inventory = Inventory(
                    product_id=products[0].id,
                    on_hand=5,
                    reserved=3,
                )
                session.add(valid_inventory)
                await session.flush()
                assert valid_inventory.on_hand - valid_inventory.reserved == 2

                await _assert_rejected(
                    session,
                    Inventory(product_id=products[1].id, on_hand=-1, reserved=0),
                )
                await _assert_rejected(
                    session,
                    Inventory(product_id=products[2].id, on_hand=1, reserved=2),
                )
                await _assert_rejected(
                    session,
                    Inventory(product_id=products[3].id, on_hand=1, reserved=-1),
                )

                reservation = Reservation(order_id=order.id, status="ACTIVE")
                session.add(reservation)
                await session.flush()
                session.add(
                    ReservationItem(
                        reservation_id=reservation.id,
                        order_item_id=order_item.id,
                        product_id=products[0].id,
                        quantity=2,
                    )
                )
                await session.flush()

                await _assert_rejected(
                    session,
                    Reservation(order_id=order.id, status="ACTIVE"),
                )
                await _assert_rejected(
                    session,
                    ReservationItem(
                        reservation_id=reservation.id,
                        order_item_id=order_item.id,
                        product_id=products[0].id,
                        quantity=2,
                    ),
                )
                await _assert_rejected(
                    session,
                    ReservationItem(
                        reservation_id=reservation.id,
                        order_item_id=order_item.id,
                        product_id=products[0].id,
                        quantity=0,
                    ),
                )
                await _assert_rejected(
                    session,
                    Reservation(order_id=order.id, status="INVALID"),
                )
                await _assert_rejected(
                    session,
                    InventoryMovement(
                        product_id=products[0].id,
                        movement_type="INVALID",
                        quantity=1,
                    ),
                )
                await _assert_rejected(
                    session,
                    InventoryMovement(
                        product_id=products[0].id,
                        movement_type="RECEIVE",
                        quantity=0,
                    ),
                )

                await session.commit()
        finally:
            async with SessionFactory() as session:
                await session.execute(
                    delete(InventoryMovement).where(
                        InventoryMovement.product_id.in_([product.id for product in products])
                    )
                )
                await session.execute(
                    delete(ReservationItem).where(
                        ReservationItem.reservation_id.in_(
                            select(Reservation.id).where(Reservation.order_id == order.id)
                        )
                    )
                )
                await session.execute(delete(Reservation).where(Reservation.order_id == order.id))
                await session.execute(
                    delete(Inventory).where(
                        Inventory.product_id.in_([product.id for product in products])
                    )
                )
                await session.execute(delete(OrderItem).where(OrderItem.order_id == order.id))
                await session.execute(delete(Order).where(Order.id == order.id))
                await session.execute(
                    delete(Product).where(Product.id.in_([product.id for product in products]))
                )
                await session.commit()
            await engine.dispose()

    asyncio.run(scenario())


async def _assert_rejected(session, record) -> None:
    try:
        async with session.begin_nested():
            session.add(record)
            await session.flush()
    except IntegrityError:
        return
    raise AssertionError(f"Database accepted invalid {type(record).__name__} data")
