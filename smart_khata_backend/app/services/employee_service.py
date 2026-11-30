import uuid
from typing import List, Optional, Dict, Any
from app.database import get_database, get_raw_database, get_current_shop, run_transaction
from app.models.schemas import EmployeeCreate, AttendanceMark, utc_now_iso
from app.auth.security import hash_password

async def _create_employee_tx(data: EmployeeCreate) -> Dict[str, Any]:
    db = get_database()
    now = utc_now_iso()

    emp_id = str(uuid.uuid4())
    user_account_id = None
    if data.create_login and data.username and data.password:
        if len(data.password) < 8:
            raise ValueError("Password must be at least 8 characters.")
        # Check username availability
        existing_user = await db["users"].find_one({"username": data.username})
        if existing_user:
            raise ValueError(f"Username '{data.username}' is already taken.")
        
        user_id = str(uuid.uuid4())
        await db["users"].insert_one({
            "_id": user_id,
            "username": data.username,
            "hashed_password": hash_password(data.password),
            "name": data.name,
            "role": "employee",
            "employee_id": emp_id,
            "shop_id": get_current_shop(),
            "is_active": True,
            "failed_logins": 0,
            "locked_until": None,
            "created_at": now,
        })
        user_account_id = user_id

    emp_doc = {
        "_id": emp_id,
        "name": data.name,
        "role_title": data.role_title,
        "salary_type": data.salary_type.lower(), # monthly or daily
        "salary_rate": data.salary_rate,
        "phone": data.phone,
        "casual_leave_quota": data.casual_leave_quota,
        "sick_leave_quota": data.sick_leave_quota,
        "leaves_taken": 0,
        "active": True,
        "user_account_id": user_account_id,
        "updated_at": now
    }
    await db["employees"].insert_one(emp_doc)
    emp_doc["id"] = emp_id
    emp_doc["remaining_casual_leaves"] = data.casual_leave_quota
    emp_doc["remaining_sick_leaves"] = data.sick_leave_quota
    return emp_doc


async def _paid_leave_used(employee_id: str, leave_type: str, year: str, exclude_date: Optional[str] = None) -> int:
    db = get_database()
    recs = await db["attendance"].find({
        "employee_id": employee_id, "status": "leave", "date": {"$regex": f"^{year}-"}
    }).to_list(400)
    return sum(
        1 for r in recs
        if (r.get("leave_type") or "casual") == leave_type and r.get("is_paid", True) and r.get("date") != exclude_date
    )


async def _with_leave_balance(e: Dict[str, Any]) -> Dict[str, Any]:
    from datetime import datetime, timezone
    year = datetime.now(timezone.utc).strftime("%Y")
    c_quota = int(e.get("casual_leave_quota", 12) or 0)
    s_quota = int(e.get("sick_leave_quota", 8) or 0)
    used_c = await _paid_leave_used(e["id"], "casual", year)
    used_s = await _paid_leave_used(e["id"], "sick", year)
    e["casual_leave_quota"] = c_quota
    e["sick_leave_quota"] = s_quota
    e["leaves_taken"] = used_c + used_s
    e["remaining_casual_leaves"] = max(0, c_quota - used_c)
    e["remaining_sick_leaves"] = max(0, s_quota - used_s)
    return e

def _salary_of(e: Dict[str, Any]) -> float:
    """Salary as stored; 0 is a real salary (unpaid helper). The default only applies when it is missing."""
    for key in ("salary_rate", "monthly_salary"):
        if e.get(key) is not None:
            return float(e[key])
    return 20000.0


async def get_employees(active_only: bool = False) -> List[Dict[str, Any]]:
    db = get_database()
    query = {"active": True} if active_only else {}
    cursor = db["employees"].find(query)
    employees = await cursor.to_list(1000)
    for e in employees:
        e["id"] = str(e.get("_id", e.get("id", "")))
        e["role_title"] = e.get("role_title") or e.get("role") or "Helper"
        e["salary_type"] = e.get("salary_type") or "monthly"
        e["salary_rate"] = _salary_of(e)
        e["updated_at"] = str(e.get("updated_at") or utc_now_iso())
        await _with_leave_balance(e)
    return employees

async def get_employee_by_id(employee_id: str) -> Optional[Dict[str, Any]]:
    db = get_database()
    doc = await db["employees"].find_one({"_id": employee_id})
    if not doc:
        doc = await db["employees"].find_one({"id": employee_id})
    if doc:
        doc["id"] = str(doc.get("_id", doc.get("id", "")))
        doc["role_title"] = doc.get("role_title") or doc.get("role") or "Helper"
        doc["salary_type"] = doc.get("salary_type") or "monthly"
        doc["salary_rate"] = _salary_of(doc)
        doc["updated_at"] = str(doc.get("updated_at") or utc_now_iso())
        await _with_leave_balance(doc)
    return doc


# Leave recording (SRS UC-06): the owner records leave for a date range; each
# day becomes an attendance record with status "leave", paid while the yearly
# quota for that type lasts and unpaid after that. There is no request/approval
# workflow: recording the leave is the approval.
async def _create_leave_request_tx(data, actor: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    from datetime import datetime, timedelta
    db = get_database()
    emp = await get_employee_by_id(data.employee_id)
    if not emp:
        raise ValueError(f"Employee '{data.employee_id}' not found.")
    leave_type = (data.leave_type or "casual").lower()
    if leave_type not in ("casual", "sick"):
        raise ValueError("Leave type must be casual or sick.")
    try:
        d1 = datetime.strptime(data.start_date, "%Y-%m-%d")
        d2 = datetime.strptime(data.end_date, "%Y-%m-%d")
    except ValueError:
        raise ValueError("Dates must be in YYYY-MM-DD format.")
    if d2 < d1:
        raise ValueError("End date must be on or after the start date.")
    days = (d2 - d1).days + 1
    if days > 62:
        raise ValueError("Record at most 62 days of leave at once.")

    req_id = str(uuid.uuid4())
    paid_days = unpaid_days = 0
    for i in range(days):
        day = (d1 + timedelta(days=i)).strftime("%Y-%m-%d")
        rec = await mark_attendance(
            AttendanceMark(employee_id=data.employee_id, date=day, status="leave", leave_type=leave_type),
            actor=actor, leave_record_id=req_id,
        )
        if rec.get("is_paid"):
            paid_days += 1
        else:
            unpaid_days += 1

    doc = {
        "_id": req_id,
        "employee_id": data.employee_id,
        "employee_name": emp["name"],
        "leave_type": leave_type,
        "start_date": data.start_date,
        "end_date": data.end_date,
        "days_requested": days,
        "paid_days": paid_days,
        "unpaid_days": unpaid_days,
        "status": "approved",
        "reason": data.reason,
        "recorded_by": (actor or {}).get("_id"),
        "created_at": utc_now_iso(),
    }
    await db["leave_requests"].insert_one(doc)
    doc["id"] = req_id
    return doc

async def get_employee_leave_requests(employee_id: str) -> List[Dict[str, Any]]:
    db = get_database()
    cursor = db["leave_requests"].find({"employee_id": employee_id})
    records = await cursor.to_list(1000)
    for r in records:
        r["id"] = r["_id"]
    return records


# Attendance Upsert Logic
def _today_local() -> str:
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) + timedelta(hours=5)).strftime("%Y-%m-%d")  # Pakistan Standard Time


async def mark_attendance(data: AttendanceMark, actor: Optional[Dict[str, Any]] = None, allow_recent_days: int = 0, leave_record_id: Optional[str] = None) -> Dict[str, Any]:
    """Records one attendance status per employee per day (SRS FR-06, UC-06).

    Employees may only mark themselves present for the current day (sync may
    replay an entry from the previous day). When an owner and an employee both
    mark the same day, the owner's entry wins; otherwise the later entry wins.
    """
    db = get_database()
    now = utc_now_iso()

    emp = await get_employee_by_id(data.employee_id)
    if not emp:
        # Fallback: check if employee exists in employees list
        all_emps = await get_employees()
        emp = next((e for e in all_emps if e.get("id") == data.employee_id or e.get("_id") == data.employee_id), None)
        if not emp:
            raise ValueError(f"Employee with ID '{data.employee_id}' not found.")

    valid_statuses = ["present", "absent", "half_day", "leave", "off"]
    status_clean = (data.status or "").lower()
    if status_clean not in valid_statuses:
        raise ValueError(f"Invalid attendance status '{data.status}'. Use one of: {', '.join(valid_statuses)}.")

    from app.services.payroll_service import is_month_locked
    if await is_month_locked(data.date[:7]):
        raise ValueError(f"Payroll for {data.date[:7]} is finalized; reopen it before changing attendance.")

    leave_type = None
    is_paid = None
    if status_clean == "leave":
        leave_type = (data.leave_type or "casual").lower()
        if leave_type not in ("casual", "sick"):
            raise ValueError("Leave type must be casual or sick.")
        quota = int(emp.get(f"{leave_type}_leave_quota", 12 if leave_type == "casual" else 8) or 0)
        used = await _paid_leave_used(data.employee_id, leave_type, data.date[:4], exclude_date=data.date)
        is_paid = used < quota

    actor_role = (actor or {}).get("role", "owner")
    if actor_role == "employee":
        from datetime import date as _date, timedelta as _td
        if data.employee_id != actor.get("employee_id"):
            raise PermissionError("Employees can only mark their own attendance.")
        if status_clean != "present":
            raise PermissionError("Employees can only mark themselves present.")
        today = _date.fromisoformat(_today_local())
        try:
            req = _date.fromisoformat(data.date)
        except ValueError:
            raise ValueError("Date must be in YYYY-MM-DD format.")
        if not (today - _td(days=allow_recent_days) <= req <= today):
            raise PermissionError("Employees can only mark attendance for today.")
        existing = await db["attendance"].find_one({"employee_id": data.employee_id, "date": data.date})
        if existing and existing.get("marked_by_role") == "owner":
            existing["id"] = str(existing.get("_id"))
            return existing

    # Upsert on (employee_id, date)
    query = {"employee_id": data.employee_id, "date": data.date}
    update = {
        "$set": {
            "employee_id": data.employee_id,
            "date": data.date,
            "status": status_clean,
            "marked_by": (actor or {}).get("_id"),
            "marked_by_role": actor_role,
            "leave_type": leave_type,
            "is_paid": is_paid,
            "leave_record_id": leave_record_id,
            "updated_at": now
        }
    }
    
    await db["attendance"].update_one(query, update, upsert=True)
    
    doc = await db["attendance"].find_one(query)
    doc_id = str(doc.get("_id", uuid.uuid4())) if doc else str(uuid.uuid4())
    return {
        "id": doc_id,
        "employee_id": data.employee_id,
        "date": data.date,
        "status": status_clean,
        "updated_at": now,
        "is_paid": is_paid,
        "leave_type": leave_type,
    }

async def get_attendance_for_date(date_str: str) -> List[Dict[str, Any]]:
    db = get_database()
    cursor = db["attendance"].find({"date": date_str})
    records = await cursor.to_list(1000)
    cleaned = []
    for r in records:
        cleaned.append({
            "id": str(r.get("_id", r.get("id", ""))),
            "employee_id": str(r.get("employee_id", "")),
            "date": str(r.get("date", date_str)),
            "status": str(r.get("status", "present")),
            "updated_at": str(r.get("updated_at") or utc_now_iso())
        })
    return cleaned

async def create_employee(*args, **kwargs) -> Dict[str, Any]:
    """Employee record and optional login together. Runs as one database transaction."""
    return await run_transaction(_create_employee_tx, *args, **kwargs)

async def create_leave_request(*args, **kwargs) -> Dict[str, Any]:
    """Leave: one attendance record per day plus the leave record. Runs as one database transaction."""
    return await run_transaction(_create_leave_request_tx, *args, **kwargs)


# ── Employee & account management (SRS UC-13, FR-15) ─────────────────────────
async def _with_username(emp: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not emp:
        return emp
    users = get_raw_database()["users"]
    u = None
    if emp.get("user_account_id"):
        u = await users.find_one({"_id": emp["user_account_id"], "shop_id": get_current_shop()})
    if u is None:  # logins created by older seeds only point from the user to the employee
        u = await users.find_one({"employee_id": emp["id"], "shop_id": get_current_shop()})
        if u:
            emp["user_account_id"] = u["_id"]
    emp["username"] = u.get("username") if u else None
    return emp


async def update_employee(employee_id: str, data) -> Optional[Dict[str, Any]]:
    db = get_database()
    changes = {k: v for k, v in data.model_dump().items() if v is not None}
    if "salary_type" in changes:
        changes["salary_type"] = changes["salary_type"].lower()
        if changes["salary_type"] not in ("monthly", "daily"):
            raise ValueError("Salary type must be monthly or daily.")
    if changes.get("salary_rate", 1) < 0 or changes.get("casual_leave_quota", 0) < 0 or changes.get("sick_leave_quota", 0) < 0:
        raise ValueError("Salary and leave quotas cannot be negative.")
    if not await db["employees"].find_one({"_id": employee_id}):
        return None
    changes["updated_at"] = utc_now_iso()
    await db["employees"].update_one({"_id": employee_id}, {"$set": changes})
    if "name" in changes:
        emp = await db["employees"].find_one({"_id": employee_id})
        if emp.get("user_account_id"):
            await get_raw_database()["users"].update_one(
                {"_id": emp["user_account_id"], "shop_id": get_current_shop()}, {"$set": {"name": changes["name"]}})
    return await _with_username(await get_employee_by_id(employee_id))


async def set_employee_active(employee_id: str, active: bool) -> Optional[Dict[str, Any]]:
    """Deactivating excludes the employee from payroll and stops the login at once."""
    db = get_database()
    emp = await db["employees"].find_one({"_id": employee_id})
    if not emp:
        return None
    await db["employees"].update_one({"_id": employee_id}, {"$set": {"active": active, "updated_at": utc_now_iso()}})
    await get_raw_database()["users"].update_many(
        {"employee_id": employee_id, "shop_id": get_current_shop()}, {"$set": {"is_active": active}})
    if emp.get("user_account_id"):
        await get_raw_database()["users"].update_one(
            {"_id": emp["user_account_id"], "shop_id": get_current_shop()}, {"$set": {"is_active": active}})
    return await _with_username(await get_employee_by_id(employee_id))


async def set_employee_login(employee_id: str, data) -> Optional[Dict[str, Any]]:
    """Creates a login for the employee, or resets the password of the existing one."""
    db = get_database()
    raw = get_raw_database()
    emp = await db["employees"].find_one({"_id": employee_id})
    if not emp:
        return None
    if len(data.password or "") < 8:
        raise ValueError("Password must be at least 8 characters.")
    user = None
    if emp.get("user_account_id"):
        user = await raw["users"].find_one({"_id": emp["user_account_id"], "shop_id": get_current_shop()})
    if user is None:
        user = await raw["users"].find_one({"employee_id": employee_id, "shop_id": get_current_shop()})
    if user:
        await raw["users"].update_one({"_id": user["_id"]}, {"$set": {
            "hashed_password": hash_password(data.password), "failed_logins": 0, "locked_until": None,
            "is_active": bool(emp.get("active", True)),
        }})
    else:
        username = (data.username or "").strip()
        if not username:
            raise ValueError("Choose a username for the new login.")
        if await raw["users"].find_one({"username": username}):
            raise ValueError(f"Username '{username}' is already taken.")
        user_id = str(uuid.uuid4())
        await raw["users"].insert_one({
            "_id": user_id, "username": username, "hashed_password": hash_password(data.password),
            "name": emp.get("name"), "role": "employee", "employee_id": employee_id,
            "shop_id": get_current_shop(), "is_active": bool(emp.get("active", True)),
            "failed_logins": 0, "locked_until": None, "created_at": utc_now_iso(),
        })
        await db["employees"].update_one({"_id": employee_id}, {"$set": {"user_account_id": user_id}})
    return await _with_username(await get_employee_by_id(employee_id))


async def disable_employee_login(employee_id: str) -> Optional[Dict[str, Any]]:
    emp = await get_database()["employees"].find_one({"_id": employee_id})
    if not emp:
        return None
    # A login is linked by employees.user_account_id or (seeded/older logins) by users.employee_id.
    users = get_raw_database()["users"]
    if emp.get("user_account_id"):
        await users.update_one(
            {"_id": emp["user_account_id"], "shop_id": get_current_shop()}, {"$set": {"is_active": False}})
    await users.update_many(
        {"employee_id": employee_id, "shop_id": get_current_shop()}, {"$set": {"is_active": False}})
    return await _with_username(await get_employee_by_id(employee_id))


async def get_employees_with_logins(active_only: bool = False) -> List[Dict[str, Any]]:
    return [await _with_username(e) for e in await get_employees(active_only)]
