from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from orderflow.modules.identity.dependencies import require_roles
from orderflow.modules.inventory.schemas import (
    InventoryItemResponse,
    InventoryReceiptRequest,
    InventoryReceiveRequest,
    InventoryReceiveResponse,
)
from orderflow.modules.inventory.service import (
    list_inventory,
    receive_inventory,
    receive_inventory_by_sku,
)
from orderflow.shared.db.session import get_db_session


router = APIRouter(prefix="/inventory", tags=["inventory"])
read_inventory_access = require_roles("ADMIN", "OPERATOR", "WAREHOUSE")
receive_inventory_access = require_roles("ADMIN", "WAREHOUSE")


@router.get("", response_model=list[InventoryItemResponse])
async def get_inventory(
    session: AsyncSession = Depends(get_db_session),
    _: object = Depends(read_inventory_access),
) -> list[InventoryItemResponse]:
    return await list_inventory(session)


@router.post(
    "/receipts",
    response_model=InventoryReceiveResponse,
    status_code=status.HTTP_200_OK,
)
async def receive_product_inventory_by_sku(
    request: InventoryReceiptRequest,
    session: AsyncSession = Depends(get_db_session),
    _: object = Depends(receive_inventory_access),
) -> InventoryReceiveResponse:
    result = await receive_inventory_by_sku(session, request.sku, request.quantity)
    if result is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return result


@router.post(
    "/{product_id}/receive",
    response_model=InventoryReceiveResponse,
    status_code=status.HTTP_200_OK,
)
async def receive_product_inventory(
    product_id: UUID,
    request: InventoryReceiveRequest,
    session: AsyncSession = Depends(get_db_session),
    _: object = Depends(receive_inventory_access),
) -> InventoryReceiveResponse:
    result = await receive_inventory(session, product_id, request.quantity)
    if result is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return result
