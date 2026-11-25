from typing import List, Optional
from fastapi import APIRouter, HTTPException, Depends, Query
from app.models.schemas import ExpenseCreate, ExpenseResponse, CashBookLedgerResponse, WalletTransferCreate
from app.auth.dependencies import require_owner
from app.services.cashbook_service import (
    create_expense, get_expenses, get_cashbook_ledger, create_wallet_transfer, InsufficientBalanceError
)

router = APIRouter(prefix="/api/cashbook", tags=["CashBook & Expenses"])


@router.post("/expenses", response_model=ExpenseResponse)
async def add_expense(
    data: ExpenseCreate,
    current_user: dict = Depends(require_owner)
):
    """Records an expense; refused if larger than the wallet balance unless override is set (FR-08)."""
    try:
        return await create_expense(data, check_balance=True)
    except InsufficientBalanceError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/transfers")
async def add_transfer(
    data: WalletTransferCreate,
    current_user: dict = Depends(require_owner)
):
    """Moves money between wallets (e.g. cash → JazzCash) as a linked pair of entries."""
    try:
        return await create_wallet_transfer(data)
    except InsufficientBalanceError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/expenses", response_model=List[ExpenseResponse])
async def list_expenses(
    category: Optional[str] = Query(None),
    current_user: dict = Depends(require_owner)
):
    return await get_expenses(category=category)


@router.get("/ledger", response_model=CashBookLedgerResponse)
async def view_ledger(
    current_user: dict = Depends(require_owner)
):
    return await get_cashbook_ledger()
