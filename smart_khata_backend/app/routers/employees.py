from typing import List
from fastapi import APIRouter, HTTPException, Depends
from app.models.schemas import EmployeeCreate, EmployeeResponse, EmployeeUpdate, EmployeeLogin, LeaveRequestCreate, LeaveRequestResponse
from app.auth.dependencies import require_owner, require_employee_or_owner
from app.services.employee_service import (
    create_employee, get_employees, get_employee_by_id,
    create_leave_request, get_employee_leave_requests,
    update_employee, set_employee_active, set_employee_login, disable_employee_login, get_employees_with_logins,
)


router = APIRouter(prefix="/api/employees", tags=["Employee HR"])

@router.post("", response_model=EmployeeResponse)
async def add_employee(
    data: EmployeeCreate,
    current_user: dict = Depends(require_owner) # Blocked for employees (403)
):
    try:
        return await create_employee(data)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("", response_model=List[EmployeeResponse])
async def list_employees(
    current_user: dict = Depends(require_owner) # Blocked for employees (403)
):
    return await get_employees_with_logins()

@router.get("/{employee_id}", response_model=EmployeeResponse)
async def get_employee(
    employee_id: str,
    current_user: dict = Depends(require_owner) # Blocked for employees (403)
):
    emp = await get_employee_by_id(employee_id)
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found.")
    return emp

@router.post("/{employee_id}/leave-requests", response_model=LeaveRequestResponse)
async def submit_leave_request(
    employee_id: str,
    data: LeaveRequestCreate,
    current_user: dict = Depends(require_owner)
):
    try:
        data.employee_id = employee_id
        return await create_leave_request(data, actor=current_user)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/{employee_id}/leave-requests", response_model=List[LeaveRequestResponse])
async def list_employee_leave_requests(
    employee_id: str,
    current_user: dict = Depends(require_owner)
):
    return await get_employee_leave_requests(employee_id)


def _found(emp):
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found.")
    return emp


@router.put("/{employee_id}", response_model=EmployeeResponse)
async def edit_employee(employee_id: str, data: EmployeeUpdate, current_user: dict = Depends(require_owner)):
    try:
        return _found(await update_employee(employee_id, data))
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@router.post("/{employee_id}/deactivate", response_model=EmployeeResponse)
async def deactivate_employee(employee_id: str, current_user: dict = Depends(require_owner)):
    """Excludes the employee from future payroll and disables the login immediately."""
    return _found(await set_employee_active(employee_id, False))


@router.post("/{employee_id}/activate", response_model=EmployeeResponse)
async def activate_employee(employee_id: str, current_user: dict = Depends(require_owner)):
    return _found(await set_employee_active(employee_id, True))


@router.post("/{employee_id}/login", response_model=EmployeeResponse)
async def create_or_reset_login(employee_id: str, data: EmployeeLogin, current_user: dict = Depends(require_owner)):
    """Creates a login for the employee, or resets the password of the existing one."""
    try:
        return _found(await set_employee_login(employee_id, data))
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@router.post("/{employee_id}/login/disable", response_model=EmployeeResponse)
async def disable_login(employee_id: str, current_user: dict = Depends(require_owner)):
    return _found(await disable_employee_login(employee_id))

