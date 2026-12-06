from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


InventorySku = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
]


class InventoryReceiveRequest(BaseModel):
    quantity: int = Field(gt=0, strict=True)


class InventoryReceiptRequest(InventoryReceiveRequest):
    sku: InventorySku


class InventoryItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    product_id: UUID
    sku: str
    name: str
    on_hand: int
    reserved: int
    available: int
    updated_at: datetime | None


class InventoryReceiveResponse(InventoryItemResponse):
    received_quantity: int
    movement_id: int


class ReservationItemResponse(BaseModel):
    order_item_id: int
    product_id: UUID
    quantity: int


class ReservationResponse(BaseModel):
    id: UUID
    order_id: UUID
    status: str
    items: list[ReservationItemResponse]
    created: bool
    failure_code: str | None = None
    failure_details: list[dict[str, object]] | None = None
