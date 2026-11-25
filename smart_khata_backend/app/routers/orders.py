from typing import List
from fastapi import APIRouter, HTTPException, Depends  # type: ignore
from app.models.schemas import OrderCreate, OrderResponse, ReturnCreate
from app.auth.dependencies import require_employee_or_owner, require_owner
from app.services.order_service import create_order, get_orders, get_order_by_id, create_return, get_returns

router = APIRouter(prefix="/api/orders", tags=["Orders & POS"])

@router.post("", response_model=OrderResponse)
async def new_order(
    data: OrderCreate,
    current_user: dict = Depends(require_employee_or_owner)
):
    try:
        return await create_order(data, created_by=current_user["_id"], allow_over_limit=current_user.get("role") == "owner")
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("", response_model=List[OrderResponse])
async def list_orders(
    current_user: dict = Depends(require_employee_or_owner)
):
    return await get_orders(created_by=current_user["_id"] if current_user.get("role") == "employee" else None)

@router.get("/{order_id}", response_model=OrderResponse)
async def get_order(
    order_id: str,
    current_user: dict = Depends(require_employee_or_owner)
):
    order = await get_order_by_id(order_id)
    if not order or (current_user.get("role") == "employee" and order.get("created_by") != current_user["_id"]):
        raise HTTPException(status_code=404, detail="Order not found.")
    return order


@router.post("/{order_id}/returns")
async def return_items(
    order_id: str,
    data: ReturnCreate,
    current_user: dict = Depends(require_owner)
):
    """Records a customer return against this order (owner only, SRS UC-04)."""
    if data.order_id != order_id:
        raise HTTPException(status_code=400, detail="Order id in the path and body must match.")
    try:
        return await create_return(data, created_by=current_user["_id"])
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le))
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@router.get("/{order_id}/returns")
async def list_order_returns(
    order_id: str,
    current_user: dict = Depends(require_owner)
):
    return await get_returns(order_id)
