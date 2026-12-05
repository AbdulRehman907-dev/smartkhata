from typing import List, Optional
from fastapi import APIRouter, HTTPException, Depends, Body  # type: ignore
from app.models.schemas import PayrollRunRequest, PayrollRunResponse, PayrollPayRequest
from app.auth.dependencies import require_owner
from app.services.payroll_service import (
    generate_payroll_run, mark_payroll_run_paid, get_payroll_runs,
    finalize_payroll_run, reopen_payroll_run, pay_payroll_line, PayrollStateError,
)

router = APIRouter(prefix="/api/payroll", tags=["Payroll HR"])


def _http(e: Exception) -> HTTPException:
    if isinstance(e, LookupError):
        return HTTPException(status_code=404, detail=str(e))
    if isinstance(e, PayrollStateError):
        return HTTPException(status_code=409, detail=str(e))
    if isinstance(e, ValueError):
        return HTTPException(status_code=400, detail=str(e))
    return HTTPException(status_code=500, detail=str(e))


@router.post("/generate", response_model=PayrollRunResponse)
async def generate_payroll(data: PayrollRunRequest, current_user: dict = Depends(require_owner)):
    try:
        return await generate_payroll_run(data)
    except Exception as e:
        raise _http(e)


@router.get("", response_model=List[PayrollRunResponse])
async def list_payroll_runs(current_user: dict = Depends(require_owner)):
    return await get_payroll_runs()


@router.post("/{payroll_id}/finalize", response_model=PayrollRunResponse)
async def finalize_payroll(payroll_id: str, current_user: dict = Depends(require_owner)):
    try:
        return await finalize_payroll_run(payroll_id)
    except Exception as e:
        raise _http(e)


@router.post("/{payroll_id}/reopen", response_model=PayrollRunResponse)
async def reopen_payroll(payroll_id: str, current_user: dict = Depends(require_owner)):
    try:
        return await reopen_payroll_run(payroll_id)
    except Exception as e:
        raise _http(e)


@router.post("/{payroll_id}/pay", response_model=PayrollRunResponse)
async def pay_payroll(
    payroll_id: str,
    data: Optional[PayrollPayRequest] = Body(None),
    current_user: dict = Depends(require_owner)
):
    try:
        return await mark_payroll_run_paid(payroll_id, wallet=(data.wallet if data else "cash"))
    except Exception as e:
        raise _http(e)


@router.post("/{payroll_id}/lines/{employee_id}/pay", response_model=PayrollRunResponse)
async def pay_payroll_line_route(
    payroll_id: str,
    employee_id: str,
    data: Optional[PayrollPayRequest] = Body(None),
    current_user: dict = Depends(require_owner)
):
    """UC-07: the owner marks one employee's salary paid from a chosen wallet."""
    try:
        return await pay_payroll_line(payroll_id, employee_id, wallet=(data.wallet if data else "cash"))
    except Exception as e:
        raise _http(e)
