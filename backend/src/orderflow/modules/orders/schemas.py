from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class OrderListItemResponse(BaseModel):
    id: UUID
    number: str
    external_number: str | None
    source: str
    customer: str
    total: float
    status: str
    created_at: datetime


class OrderCustomerResponse(BaseModel):
    name: str
    email: str | None
    phone: str | None = None


class OrderItemResponse(BaseModel):
    id: int
    name: str
    sku: str | None
    quantity: int
    reserved_quantity: int
    unit_price: float
    total: float


class OrderDetailResponse(OrderListItemResponse):
    external_id: str | None = None
    reservation_status: Literal[
        "reserved", "failed", "released", "consumed", "not_reserved"
    ]
    reservation_error: str | None = None
    customer: OrderCustomerResponse
    items: list[OrderItemResponse]
    subtotal: Decimal | None = None
    shipping: Decimal | None = None
    discount: Decimal | None = None
    tax: Decimal | None = None
