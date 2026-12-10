from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from orderflow.modules.identity.dependencies import require_roles
from orderflow.modules.inventory.schemas import ReservationDetailsResponse
from orderflow.modules.inventory.service import get_order_reservation
from orderflow.modules.orders.schemas import OrderDetailResponse, OrderListItemResponse
from orderflow.modules.orders.service import get_order, list_orders
from orderflow.shared.db.session import get_db_session


router = APIRouter(prefix="/orders", tags=["orders"])
read_order_access = require_roles("ADMIN", "OPERATOR", "WAREHOUSE")


@router.get("", response_model=list[OrderListItemResponse])
async def get_orders(
    response: Response,
    status_filter: str | None = Query(default=None, alias="status", min_length=1, max_length=30),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
    _: object = Depends(read_order_access),
) -> list[OrderListItemResponse]:
    normalized_status = status_filter.strip() if status_filter is not None else None
    if status_filter is not None and not normalized_status:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Status must not be blank",
        )

    orders, total_count = await list_orders(
        session,
        page=page,
        page_size=page_size,
        status_filter=normalized_status,
    )
    response.headers["X-Total-Count"] = str(total_count)
    response.headers["X-Page"] = str(page)
    response.headers["X-Page-Size"] = str(page_size)
    return [OrderListItemResponse.model_validate(order) for order in orders]


@router.get("/{order_id}", response_model=OrderDetailResponse)
async def get_order_by_id(
    order_id: UUID,
    session: AsyncSession = Depends(get_db_session),
    _: object = Depends(read_order_access),
) -> OrderDetailResponse:
    order = await get_order(session, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return OrderDetailResponse.model_validate(order)


@router.get("/{order_id}/reservation", response_model=ReservationDetailsResponse)
async def get_order_reservation_by_id(
    order_id: UUID,
    session: AsyncSession = Depends(get_db_session),
    _: object = Depends(read_order_access),
) -> ReservationDetailsResponse:
    reservation = await get_order_reservation(session, order_id)
    if reservation is None:
        raise HTTPException(status_code=404, detail="Order reservation not found")
    return reservation
