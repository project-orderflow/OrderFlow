from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from orderflow.modules.catalog.models import Product
from orderflow.modules.inventory.models import (
    Inventory,
    InventoryMovement,
    Reservation,
    ReservationItem,
)
from orderflow.modules.inventory.schemas import (
    InventoryItemResponse,
    InventoryReceiveResponse,
    ReservationItemResponse,
    ReservationResponse,
)
from orderflow.modules.orders.models import Order


RESERVABLE_ORDER_STATUSES = frozenset({"pending", "on-hold", "processing"})
RELEASING_ORDER_STATUSES = frozenset({"cancelled", "failed", "refunded"})


async def list_inventory(session: AsyncSession) -> list[InventoryItemResponse]:
    rows = await session.execute(
        select(Product, Inventory)
        .outerjoin(Inventory, Inventory.product_id == Product.id)
        .order_by(Product.sku)
    )

    result: list[InventoryItemResponse] = []
    for product, inventory in rows:
        on_hand = inventory.on_hand if inventory is not None else 0
        reserved = inventory.reserved if inventory is not None else 0
        result.append(
            InventoryItemResponse(
                product_id=product.id,
                sku=product.sku,
                name=product.name,
                on_hand=on_hand,
                reserved=reserved,
                available=on_hand - reserved,
                updated_at=inventory.updated_at if inventory is not None else None,
            )
        )
    return result


async def list_inventory_movements(
    session: AsyncSession,
    product_id: UUID,
    *,
    page: int,
    page_size: int,
) -> tuple[list[InventoryMovement], int] | None:
    product_exists = await session.scalar(
        select(Product.id).where(Product.id == product_id)
    )
    if product_exists is None:
        return None

    total_count = await session.scalar(
        select(func.count(InventoryMovement.id)).where(
            InventoryMovement.product_id == product_id
        )
    ) or 0
    movements = await session.scalars(
        select(InventoryMovement)
        .where(InventoryMovement.product_id == product_id)
        .order_by(InventoryMovement.created_at.desc(), InventoryMovement.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(movements), total_count


async def receive_inventory(
    session: AsyncSession,
    product_id: UUID,
    quantity: int,
) -> InventoryReceiveResponse | None:
    product = await session.get(Product, product_id)
    if product is None:
        return None

    return await _record_inventory_receipt(session, product, quantity)


async def receive_inventory_by_sku(
    session: AsyncSession,
    sku: str,
    quantity: int,
) -> InventoryReceiveResponse | None:
    product = await session.scalar(select(Product).where(Product.sku == sku))
    if product is None:
        return None

    return await _record_inventory_receipt(session, product, quantity)


async def _record_inventory_receipt(
    session: AsyncSession,
    product: Product,
    quantity: int,
) -> InventoryReceiveResponse:
    product_id = product.id
    inventory_insert = postgresql_insert(Inventory).values(
        product_id=product_id,
        on_hand=quantity,
        reserved=0,
    )
    inventory_statement = (
        inventory_insert.on_conflict_do_update(
            index_elements=[Inventory.product_id],
            set_={
                "on_hand": Inventory.on_hand + inventory_insert.excluded.on_hand,
                "updated_at": func.now(),
            },
        )
        .returning(Inventory)
    )
    inventory = (await session.execute(inventory_statement)).scalar_one()

    movement = InventoryMovement(
        product_id=product_id,
        movement_type="RECEIVE",
        quantity=quantity,
    )
    session.add(movement)
    await session.flush()
    await session.commit()
    await session.refresh(inventory)
    await session.refresh(movement)

    return InventoryReceiveResponse(
        product_id=product.id,
        sku=product.sku,
        name=product.name,
        on_hand=inventory.on_hand,
        reserved=inventory.reserved,
        available=inventory.on_hand - inventory.reserved,
        updated_at=inventory.updated_at,
        received_quantity=quantity,
        movement_id=movement.id,
    )


class OrderNotFoundError(Exception):
    pass


class InventoryBalanceError(Exception):
    pass


class OrderCannotBeReservedError(Exception):
    def __init__(self, code: str, items: list[dict[str, object]]) -> None:
        self.code = code
        self.items = items


async def reserve_order(session: AsyncSession, order_id: UUID) -> ReservationResponse:
    async with session.begin():
        # Every operation for the same order takes this lock before inventory locks.
        order = await session.scalar(
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.id == order_id)
            .with_for_update()
        )
        if order is None:
            raise OrderNotFoundError
        reservation = await apply_order_reservation(session, order)
        if reservation is None:
            raise OrderCannotBeReservedError("UNSUPPORTED_ORDER_STATUS", [])
        return reservation


async def apply_order_reservation(
    session: AsyncSession,
    order: Order,
) -> ReservationResponse | None:
    """Apply stock effects inside the caller's transaction with the order locked."""
    if order.status in RESERVABLE_ORDER_STATUSES:
        return await _reserve_order(session, order)
    if order.status in RELEASING_ORDER_STATUSES:
        return await _close_reservation(session, order.id, consume=False)
    if order.status == "completed":
        reservation = await _reserve_order(session, order)
        if reservation.status != "ACTIVE":
            return reservation
        return await _close_reservation(session, order.id, consume=True)

    # Draft and custom WooCommerce statuses do not move stock automatically.
    return await get_order_reservation(session, order.id)


async def get_order_reservation(
    session: AsyncSession,
    order_id: UUID,
) -> ReservationResponse | None:
    reservation = await session.scalar(
        select(Reservation).where(Reservation.order_id == order_id)
    )
    if reservation is None:
        return None
    items = await session.scalars(
        select(ReservationItem)
        .where(ReservationItem.reservation_id == reservation.id)
        .order_by(ReservationItem.order_item_id)
    )
    return _reservation_response(reservation, list(items), created=False)


async def release_order_reservation(
    session: AsyncSession,
    order_id: UUID,
) -> ReservationResponse:
    """Release an order's active stock hold inside the caller's transaction."""
    return await _close_reservation(session, order_id, consume=False)


async def consume_order_reservation(
    session: AsyncSession,
    order_id: UUID,
) -> ReservationResponse:
    """Consume an order's active stock hold inside the caller's transaction."""
    return await _close_reservation(session, order_id, consume=True)


async def flag_payment_reservation_exception(
    session: AsyncSession,
    order_id: UUID,
    *,
    failure_code: str,
    failure_details: list[dict[str, object]],
) -> ReservationResponse:
    reservation = await session.scalar(
        select(Reservation).where(Reservation.order_id == order_id).with_for_update()
    )
    created = reservation is None
    if reservation is None:
        reservation = Reservation(
            order_id=order_id,
            status="FAILED",
            failure_code=failure_code,
            failure_details=failure_details,
        )
        session.add(reservation)
        await session.flush()
    else:
        reservation.failure_code = failure_code
        reservation.failure_details = failure_details

    items = await session.scalars(
        select(ReservationItem)
        .where(ReservationItem.reservation_id == reservation.id)
        .order_by(ReservationItem.order_item_id)
    )
    return _reservation_response(reservation, list(items), created=created)


async def _close_reservation(
    session: AsyncSession,
    order_id: UUID,
    *,
    consume: bool,
) -> ReservationResponse:
    reservation = await session.scalar(
        select(Reservation).where(Reservation.order_id == order_id).with_for_update()
    )
    if reservation is None:
        if consume:
            raise InventoryBalanceError
        reservation = Reservation(order_id=order_id, status="RELEASED")
        session.add(reservation)
        await session.flush()
        return _reservation_response(reservation, [], created=True)

    items = list(await session.scalars(
        select(ReservationItem)
        .where(ReservationItem.reservation_id == reservation.id)
        .order_by(ReservationItem.order_item_id)
    ))
    if reservation.status != "ACTIVE":
        # A refund/cancellation after shipment is not a physical goods return.
        if not consume and reservation.status != "CONSUMED":
            reservation.status = "RELEASED"
            reservation.failure_code = None
            reservation.failure_details = None
            await session.flush()
        return _reservation_response(reservation, items, created=False)

    quantities: dict[UUID, int] = {}
    for item in items:
        quantities[item.product_id] = quantities.get(item.product_id, 0) + item.quantity
    inventories = await session.scalars(
        select(Inventory)
        .where(Inventory.product_id.in_(quantities))
        .order_by(Inventory.product_id)
        .with_for_update()
    )
    by_product = {inventory.product_id: inventory for inventory in inventories}
    # Validate every row before changing any balance or ledger entry.
    if not items or any(
        product_id not in by_product
        or by_product[product_id].reserved < quantity
        or by_product[product_id].on_hand < quantity
        for product_id, quantity in quantities.items()
    ):
        raise InventoryBalanceError

    for product_id, quantity in quantities.items():
        inventory = by_product[product_id]
        inventory.reserved -= quantity
        if consume:
            inventory.on_hand -= quantity
        session.add(InventoryMovement(
            product_id=product_id,
            order_id=order_id,
            reservation_id=reservation.id,
            movement_type="PICK" if consume else "RELEASE",
            quantity=quantity,
        ))
    reservation.status = "CONSUMED" if consume else "RELEASED"
    reservation.failure_code = None
    reservation.failure_details = None
    await session.flush()
    return _reservation_response(reservation, items, created=False)


async def _reserve_order(session: AsyncSession, order: Order) -> ReservationResponse:
    order_id = order.id
    existing_reservation = await session.scalar(
        select(Reservation)
        .where(Reservation.order_id == order_id)
        .with_for_update()
    )
    if existing_reservation is not None and existing_reservation.status == "ACTIVE":
        existing_items = await session.scalars(
            select(ReservationItem)
            .where(ReservationItem.reservation_id == existing_reservation.id)
            .order_by(ReservationItem.order_item_id)
        )
        return _reservation_response(existing_reservation, list(existing_items), created=False)
    if existing_reservation is not None and existing_reservation.status == "CONSUMED":
        existing_items = await session.scalars(
            select(ReservationItem)
            .where(ReservationItem.reservation_id == existing_reservation.id)
            .order_by(ReservationItem.order_item_id)
        )
        return _reservation_response(existing_reservation, list(existing_items), created=False)

    try:
        if not order.items:
            raise OrderCannotBeReservedError("EMPTY_ORDER", [])

        unmapped_items = [
            {"order_item_id": item.id, "sku": item.external_sku, "name": item.name}
            for item in order.items
            if item.product_id is None
        ]
        if unmapped_items:
            raise OrderCannotBeReservedError("UNMAPPED_PRODUCT", unmapped_items)

        quantities_by_product: dict[UUID, int] = {}
        for item in order.items:
            assert item.product_id is not None
            if item.quantity <= 0:
                raise OrderCannotBeReservedError(
                    "INVALID_ORDER_QUANTITY",
                    [{"order_item_id": item.id, "quantity": item.quantity}],
                )
            quantities_by_product[item.product_id] = (
                quantities_by_product.get(item.product_id, 0) + item.quantity
            )

        products = await session.scalars(
            select(Product).where(Product.id.in_(quantities_by_product))
        )
        products_by_id = {product.id: product for product in products}
        inventory_rows = await session.scalars(
            select(Inventory)
            .where(Inventory.product_id.in_(quantities_by_product))
            .order_by(Inventory.product_id)
            .with_for_update()
        )
        inventory_by_product = {
            inventory.product_id: inventory for inventory in inventory_rows
        }

        shortages: list[dict[str, object]] = []
        for product_id, requested_quantity in quantities_by_product.items():
            inventory = inventory_by_product.get(product_id)
            available = (
                inventory.on_hand - inventory.reserved if inventory is not None else 0
            )
            if available < requested_quantity:
                product = products_by_id.get(product_id)
                matching_item = next(
                    item for item in order.items if item.product_id == product_id
                )
                shortages.append(
                    {
                        "product_id": str(product_id),
                        "sku": product.sku if product is not None else matching_item.external_sku,
                        "name": product.name if product is not None else matching_item.name,
                        "requested": requested_quantity,
                        "available": available,
                    }
                )
        if shortages:
            raise OrderCannotBeReservedError("OUT_OF_STOCK", shortages)
    except OrderCannotBeReservedError as error:
        reservation = existing_reservation
        created = reservation is None
        if reservation is None:
            reservation = Reservation(order_id=order_id, status="FAILED")
            session.add(reservation)
        else:
            reservation.status = "FAILED"
            await session.execute(
                delete(ReservationItem).where(ReservationItem.reservation_id == reservation.id)
            )
        reservation.failure_code = error.code
        reservation.failure_details = error.items
        await session.flush()
        return ReservationResponse(
            id=reservation.id,
            order_id=reservation.order_id,
            status=reservation.status,
            items=[],
            created=created,
            failure_code=reservation.failure_code,
            failure_details=reservation.failure_details,
        )

    if existing_reservation is None:
        reservation = Reservation(order_id=order_id, status="ACTIVE")
        session.add(reservation)
        await session.flush()
    else:
        reservation = existing_reservation
        await session.execute(
            delete(ReservationItem).where(
                ReservationItem.reservation_id == reservation.id
            )
        )
        reservation.status = "ACTIVE"
        reservation.failure_code = None
        reservation.failure_details = None

    reservation_items: list[ReservationItem] = []
    for item in order.items:
        assert item.product_id is not None
        reservation_items.append(
            ReservationItem(
                reservation_id=reservation.id,
                order_item_id=item.id,
                product_id=item.product_id,
                quantity=item.quantity,
            )
        )
    session.add_all(reservation_items)

    for product_id, quantity in quantities_by_product.items():
        inventory = inventory_by_product[product_id]
        inventory.reserved += quantity
        session.add(
            InventoryMovement(
                product_id=product_id,
                reservation_id=reservation.id,
                order_id=order_id,
                movement_type="RESERVE",
                quantity=quantity,
            )
        )

    await session.flush()
    return _reservation_response(reservation, reservation_items, created=True)


def _reservation_response(
    reservation: Reservation,
    items: list[ReservationItem],
    *,
    created: bool,
) -> ReservationResponse:
    return ReservationResponse(
        id=reservation.id,
        order_id=reservation.order_id,
        status=reservation.status,
        items=[
            ReservationItemResponse(
                order_item_id=item.order_item_id,
                product_id=item.product_id,
                quantity=item.quantity,
            )
            for item in items
        ],
        created=created,
        failure_code=reservation.failure_code,
        failure_details=reservation.failure_details,
    )
