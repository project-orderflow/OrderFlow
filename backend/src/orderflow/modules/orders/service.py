from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from orderflow.modules.inventory.models import Reservation
from orderflow.modules.orders.models import ExternalOrder, Order


async def list_orders(
    session: AsyncSession,
    *,
    page: int,
    page_size: int,
    status_filter: str | None,
) -> tuple[list[dict[str, object]], int]:
    statement = select(Order).options(selectinload(Order.external_order))
    count_statement = select(func.count(Order.id))

    if status_filter is not None:
        statement = statement.where(Order.status == status_filter)
        count_statement = count_statement.where(Order.status == status_filter)

    total_count = await session.scalar(count_statement) or 0
    orders = await session.scalars(
        statement
        .order_by(Order.created_at.desc(), Order.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return [_to_list_item(order) for order in orders], total_count


async def get_order(session: AsyncSession, order_id: UUID) -> dict[str, object] | None:
    order = await session.scalar(
        select(Order)
        .options(
            selectinload(Order.external_order),
            selectinload(Order.items),
        )
        .where(Order.id == order_id)
    )
    if order is None:
        return None

    external_order = order.external_order
    reservation = await session.scalar(
        select(Reservation)
        .options(selectinload(Reservation.items))
        .where(Reservation.order_id == order.id)
    )
    reserved_quantities = (
        {item.order_item_id: item.quantity for item in reservation.items}
        if reservation is not None
        else {}
    )
    reservation_status = (
        {
            "ACTIVE": "reserved",
            "FAILED": "failed",
            "RELEASED": "released",
            "CONSUMED": "consumed",
        }.get(reservation.status, "not_reserved")
        if reservation is not None
        else "not_reserved"
    )

    return {
        **_to_list_item(order),
        "external_id": external_order.external_order_id if external_order else None,
        "reservation_status": reservation_status,
        "reservation_error": reservation.failure_code if reservation is not None else None,
        "customer": {
            "name": order.customer_name or order.customer_email or "Покупатель не указан",
            "email": order.customer_email,
            "phone": None,
        },
        "items": [
            {
                "id": item.id,
                "name": item.name,
                "sku": item.external_sku,
                "quantity": item.quantity,
                "reserved_quantity": reserved_quantities.get(item.id, 0),
                "unit_price": float(item.unit_price),
                "total": float(item.line_total),
            }
            for item in sorted(order.items, key=lambda order_item: order_item.id)
        ],
    }


def _to_list_item(order: Order) -> dict[str, object]:
    external_order: ExternalOrder | None = order.external_order
    source = "internal"
    external_number = None
    if external_order is not None:
        source = (
            "woocommerce"
            if external_order.external_system.startswith("woocommerce://")
            else external_order.external_system
        )
        external_number = external_order.external_order_id

    return {
        "id": order.id,
        "number": order.number,
        "external_number": external_number,
        "source": source,
        "customer": order.customer_name or order.customer_email or "Покупатель не указан",
        "total": float(order.total),
        "status": order.status,
        "created_at": order.created_at,
    }
