from typing import List
from fastapi import APIRouter, HTTPException, Depends # type: ignore
from app.models.schemas import SupplierCreate, SupplierResponse, PurchaseOrderCreate, SupplierPaymentCreate
from app.auth.dependencies import require_owner, require_employee_or_owner
from app.services.inventory_service import (
    create_supplier, get_suppliers, get_supplier_by_id, create_purchase_order,
    pay_supplier, get_supplier_history,
)

router = APIRouter(prefix="/api/suppliers", tags=["Suppliers"])

@router.post("", response_model=SupplierResponse)
async def add_supplier(
    data: SupplierCreate,
    current_user: dict = Depends(require_owner)
):
    return await create_supplier(data)

@router.get("", response_model=List[SupplierResponse])
async def list_suppliers(
    current_user: dict = Depends(require_owner)
):
    return await get_suppliers()

@router.get("/{supplier_id}", response_model=SupplierResponse)
async def get_supplier(
    supplier_id: str,
    current_user: dict = Depends(require_owner)
):
    sup = await get_supplier_by_id(supplier_id)
    if not sup:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    return sup

@router.post("/purchase-orders")
async def add_purchase_order(
    po_data: PurchaseOrderCreate,
    current_user: dict = Depends(require_owner)
):
    try:
        return await create_purchase_order(po_data)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{supplier_id}/payments")
async def add_supplier_payment(supplier_id: str, data: SupplierPaymentCreate, current_user: dict = Depends(require_owner)):
    """Pays part or all of what the shop owes this supplier (owner only, online)."""
    try:
        res = await pay_supplier(supplier_id, data)
        res.pop("duplicate", None)
        return res
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le))
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@router.get("/{supplier_id}/history")
async def supplier_history(supplier_id: str, current_user: dict = Depends(require_owner)):
    if not await get_supplier_by_id(supplier_id):
        raise HTTPException(status_code=404, detail="Supplier not found.")
    return await get_supplier_history(supplier_id)

