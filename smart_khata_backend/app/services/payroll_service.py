import uuid
import calendar
from typing import List, Dict, Any, Optional
from app.database import get_database, run_transaction
from app.models.schemas import PayrollRunRequest, utc_now_iso
from app.services.employee_service import get_employees

WALLETS = ["cash", "jazzcash", "easypaisa", "nayapay", "bank"]


class PayrollStateError(ValueError):
    """Raised when an action is not allowed in the payroll record's current state."""


def _parse_month(month_str: str):
    try:
        year, month = map(int, month_str.split("-"))
        _, days_in_month = calendar.monthrange(year, month)
        return year, month, days_in_month
    except Exception:
        raise ValueError(f"Invalid month format '{month_str}'. Expected 'YYYY-MM'.")


async def is_month_locked(month_str: str) -> bool:
    """True when the month's payroll is finalized or paid (attendance can no longer change)."""
    db = get_database()
    run = await db["payroll_runs"].find_one({"month": month_str})
    return bool(run and run.get("status", "paid" if run.get("paid") else "calculated") in ("finalized", "paid"))


async def _calculate_lines(month_str: str) -> tuple:
    """Salary per employee from attendance and leave (SRS FR-07).

    Monthly: salary - salary / days_in_month x (absent + unpaid leave + 0.5 x half days)
    Daily:   rate x (present + paid leave + 0.5 x half days)
    """
    db = get_database()
    _, _, days_in_month = _parse_month(month_str)
    employees = await get_employees(active_only=True)
    lines: List[Dict[str, Any]] = []
    total = 0.0

    for emp in employees:
        emp_id = emp["id"]
        records = await db["attendance"].find({
            "employee_id": emp_id, "date": {"$regex": f"^{month_str}-"}
        }).to_list(62)
        by_date = {r["date"]: r for r in records}

        present = sum(1 for r in by_date.values() if r.get("status") == "present")
        absent = sum(1 for r in by_date.values() if r.get("status") == "absent")
        half_days = sum(1 for r in by_date.values() if r.get("status") == "half_day")
        off_days = sum(1 for r in by_date.values() if r.get("status") == "off")
        leave = [r for r in by_date.values() if r.get("status") == "leave"]
        paid_leave = sum(1 for r in leave if r.get("is_paid", True))
        unpaid_leave = len(leave) - paid_leave
        unmarked = days_in_month - len(by_date)

        salary_type = (emp.get("salary_type") or "monthly").lower()
        rate = float(emp.get("salary_rate") or 0.0)
        if salary_type == "monthly":
            unpaid_days = absent + unpaid_leave + 0.5 * half_days
            deductions = rate / days_in_month * unpaid_days if days_in_month else 0.0
            net = rate - deductions
            days_worked = present + paid_leave + 0.5 * half_days
        else:
            net = rate * (present + paid_leave + 0.5 * half_days)
            deductions = 0.0
            days_worked = present + 0.5 * half_days
        net = round(max(0.0, net), 2)
        total += net

        lines.append({
            "employee_id": emp_id,
            "employee_name": emp["name"],
            "salary_type": salary_type,
            "salary_rate": rate,
            "days_worked": days_worked,
            "present_days": present,
            "leave_days": len(leave),
            "paid_leave_days": paid_leave,
            "unpaid_leave_days": unpaid_leave,
            "absence_days": absent,
            "half_days": half_days,
            "off_days": off_days,
            "unmarked_days": unmarked,
            "deductions": round(deductions, 2),
            "calculated_salary": net,
        })
    return lines, round(total, 2)


def _out(run: Dict[str, Any]) -> Dict[str, Any]:
    run["id"] = run["_id"]
    run.setdefault("status", "paid" if run.get("paid") else "calculated")
    month_paid = run["status"] == "paid"
    for line in run.get("lines") or []:  # months paid before salaries were paid one by one
        line.setdefault("paid", month_paid)
        line.setdefault("paid_at", run.get("paid_at") if month_paid else None)
        line.setdefault("paid_wallet", run.get("paid_wallet") if month_paid else None)
    return run


def _wallet(wallet: Optional[str]) -> str:
    wallet = (wallet or "cash").lower()
    if wallet not in WALLETS:
        raise ValueError(f"Unknown wallet '{wallet}'.")
    return wallet


async def generate_payroll_run(request: PayrollRunRequest) -> Dict[str, Any]:
    """Calculates (or recalculates) the month's payroll. Finalized or paid months are never recalculated."""
    db = get_database()
    month_str = request.month
    _parse_month(month_str)
    existing = await db["payroll_runs"].find_one({"month": month_str})
    if existing and _out(existing)["status"] in ("finalized", "paid"):
        raise PayrollStateError(f"Payroll for {month_str} is {existing['status']}. Reopen it before recalculating.")

    lines, total = await _calculate_lines(month_str)
    now = utc_now_iso()
    if existing:
        await db["payroll_runs"].update_one(
            {"_id": existing["_id"]},
            {"$set": {"lines": lines, "total_payout": total, "status": "calculated", "updated_at": now}},
        )
        return _out(await db["payroll_runs"].find_one({"_id": existing["_id"]}))

    run_doc = {
        "_id": str(uuid.uuid4()),
        "month": month_str,
        "lines": lines,
        "total_payout": total,
        "status": "calculated",
        "paid": False,
        "paid_at": None,
        "paid_wallet": None,
        "finalized_at": None,
        "created_at": now,
    }
    await db["payroll_runs"].insert_one(run_doc)
    return _out(run_doc)


async def _get_run(payroll_id: str) -> Dict[str, Any]:
    run = await get_database()["payroll_runs"].find_one({"_id": payroll_id})
    if not run:
        raise LookupError(f"Payroll run with ID '{payroll_id}' not found.")
    return _out(run)


async def finalize_payroll_run(payroll_id: str) -> Dict[str, Any]:
    """Locks the month. Refused while any employee has days without attendance."""
    db = get_database()
    run = await _get_run(payroll_id)
    if run["status"] != "calculated":
        raise PayrollStateError(f"Only a calculated payroll can be finalized (this one is {run['status']}).")
    # Recalculate so the locked figures match the latest attendance
    lines, total = await _calculate_lines(run["month"])
    missing = [f"{l['employee_name']} ({l['unmarked_days']} days)" for l in lines if l["unmarked_days"] > 0]
    if missing:
        raise PayrollStateError("Attendance is not marked for every day: " + ", ".join(missing))
    now = utc_now_iso()
    await db["payroll_runs"].update_one(
        {"_id": payroll_id},
        {"$set": {"lines": lines, "total_payout": total, "status": "finalized", "finalized_at": now}},
    )
    return await _get_run(payroll_id)


async def reopen_payroll_run(payroll_id: str) -> Dict[str, Any]:
    """Explicit owner action: a finalized (not yet paid) month becomes editable again."""
    db = get_database()
    run = await _get_run(payroll_id)
    if run["status"] != "finalized":
        raise PayrollStateError(f"Only a finalized payroll can be reopened (this one is {run['status']}).")
    paid = [l["employee_name"] for l in run.get("lines") or [] if l.get("paid")]
    if paid:  # recalculating would forget those payments
        raise PayrollStateError(f"Salary already paid to {', '.join(paid)}; a month with salary payments "
                                "cannot be reopened.")
    await db["payroll_runs"].update_one({"_id": payroll_id}, {"$set": {"status": "calculated", "finalized_at": None}})
    return await _get_run(payroll_id)


async def _pay_lines(run: Dict[str, Any], lines: List[Dict[str, Any]], wallet: str, note: str) -> None:
    """Marks the given lines paid, posts their salary as one cash book expense, and closes the month
    once every salary in it is paid (SDD 4.1.2: a paid record posts a cash book expense)."""
    db = get_database()
    now = utc_now_iso()
    amount = round(sum(float(l.get("calculated_salary") or 0) for l in lines), 2)
    if amount > 0:
        await db["expenses"].insert_one({
            "_id": str(uuid.uuid4()),
            "category": "salary",
            "amount": amount,
            "payment_method": wallet,
            "note": note,
            "source_type": "payroll",
            "source_id": run["id"],
            "date": now,
        })
    for line in lines:
        line.update(paid=True, paid_at=now, paid_wallet=wallet)
    update: Dict[str, Any] = {"lines": run["lines"]}
    if all(l.get("paid") for l in run["lines"]):
        update.update(status="paid", paid=True, paid_at=now, paid_wallet=wallet)
    await db["payroll_runs"].update_one({"_id": run["id"]}, {"$set": update})


async def _mark_payroll_run_paid_tx(payroll_id: str, wallet: str = "cash") -> Dict[str, Any]:
    """Pays every salary of a finalized month that is not paid yet, from the chosen wallet.
    A salary already paid on its own (on the Payroll screen or by voice) is never paid again."""
    run = await _get_run(payroll_id)
    if run["status"] == "paid":
        return run
    if run["status"] != "finalized":
        raise PayrollStateError("Finalize the payroll before marking it paid.")
    wallet = _wallet(wallet)
    unpaid = [l for l in run["lines"] if not l.get("paid")]
    note = f"Payroll payout for month {run['month']}"
    if len(unpaid) < len(run["lines"]):
        note += f" (salaries not paid earlier: {', '.join(l['employee_name'] for l in unpaid)})"
    await _pay_lines(run, unpaid, wallet, note)
    return await _get_run(payroll_id)


async def _pay_payroll_line_tx(payroll_id: str, employee_id: str, wallet: str = "cash") -> Dict[str, Any]:
    """UC-07 step 4: pays one employee's salary from a finalized month, at the payroll amount."""
    run = await _get_run(payroll_id)
    if run["status"] == "calculated":
        raise PayrollStateError("Finalize the payroll before paying a salary.")
    line = next((l for l in run.get("lines") or [] if l.get("employee_id") == employee_id), None)
    if line is None:
        raise LookupError(f"This employee is not in the payroll for {run['month']}.")
    if line.get("paid"):
        raise PayrollStateError(f"{line['employee_name']}'s salary for {run['month']} is already paid.")
    await _pay_lines(run, [line], _wallet(wallet), f"Salary for {run['month']}: {line['employee_name']}")
    return await _get_run(payroll_id)


async def pay_payroll_line(*args, **kwargs) -> Dict[str, Any]:
    """One salary: cash book expense and paid status together, in one database transaction."""
    return await run_transaction(_pay_payroll_line_tx, *args, **kwargs)


async def get_payroll_runs() -> List[Dict[str, Any]]:
    runs = await get_database()["payroll_runs"].find({}).sort("created_at", -1).to_list(100)
    return [_out(r) for r in runs]

async def mark_payroll_run_paid(*args, **kwargs) -> Dict[str, Any]:
    """Salary payment: cash book expense and paid status together. Runs as one database transaction."""
    return await run_transaction(_mark_payroll_run_paid_tx, *args, **kwargs)
