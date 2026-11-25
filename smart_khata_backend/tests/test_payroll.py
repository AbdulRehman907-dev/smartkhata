import pytest  # type: ignore
from httpx import AsyncClient  # type: ignore

MONTH = "2026-06"  # 30 days


async def _employee(client, headers, name, salary_type, rate, casual=12, sick=8):
    res = await client.post("/api/employees", json={
        "name": name, "role_title": "Helper", "salary_type": salary_type, "salary_rate": rate,
        "phone": "03001112233", "casual_leave_quota": casual, "sick_leave_quota": sick,
    }, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()["id"]


async def _mark(client, headers, emp_id, day, status, **extra):
    res = await client.post("/api/attendance", json={
        "employee_id": emp_id, "date": f"{MONTH}-{day:02d}", "status": status, **extra}, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


async def _fill_off(client, headers, emp_id, marked_days):
    for d in range(1, 31):
        if d not in marked_days:
            await _mark(client, headers, emp_id, d, "off")


@pytest.mark.asyncio
async def test_payroll_calculation_and_expense_logging(client: AsyncClient, owner_headers):
    emp_m = await _employee(client, owner_headers, "Kamran Monthly", "monthly", 30000.0)
    emp_d = await _employee(client, owner_headers, "Zahid Daily", "daily", 1000.0)

    # Monthly: 2 absent, 1 half day, 2 paid leave days
    await _mark(client, owner_headers, emp_m, 1, "absent")
    await _mark(client, owner_headers, emp_m, 2, "absent")
    await _mark(client, owner_headers, emp_m, 3, "half_day")
    await _mark(client, owner_headers, emp_m, 4, "leave")
    await _mark(client, owner_headers, emp_m, 5, "leave")
    # Daily: 5 present, 2 half days, 1 paid leave, 1 absent
    for d in range(1, 6):
        await _mark(client, owner_headers, emp_d, d, "present")
    await _mark(client, owner_headers, emp_d, 6, "half_day")
    await _mark(client, owner_headers, emp_d, 7, "half_day")
    await _mark(client, owner_headers, emp_d, 8, "leave")
    await _mark(client, owner_headers, emp_d, 9, "absent")

    gen = await client.post("/api/payroll/generate", json={"month": MONTH}, headers=owner_headers)
    assert gen.status_code == 200
    run = gen.json()
    lines = {l["employee_name"]: l for l in run["lines"]}
    # SRS FR-07: monthly = 30000 - 30000/30 x (2 + 0 + 0.5) = 27500
    assert lines["Kamran Monthly"]["calculated_salary"] == 27500.0
    # SRS FR-07: daily = 1000 x (5 + 1 paid leave + 0.5 x 2) = 7000
    assert lines["Zahid Daily"]["calculated_salary"] == 7000.0
    assert run["total_payout"] == 34500.0
    assert run["status"] == "calculated"

    # Paying before finalizing is refused; finalizing with unmarked days is refused
    assert (await client.post(f"/api/payroll/{run['id']}/pay", headers=owner_headers)).status_code == 409
    res = await client.post(f"/api/payroll/{run['id']}/finalize", headers=owner_headers)
    assert res.status_code == 409 and "Kamran Monthly" in res.json()["detail"]

    await _fill_off(client, owner_headers, emp_m, {1, 2, 3, 4, 5})
    await _fill_off(client, owner_headers, emp_d, set(range(1, 10)))
    fin = await client.post(f"/api/payroll/{run['id']}/finalize", headers=owner_headers)
    assert fin.status_code == 200 and fin.json()["status"] == "finalized"

    # A finalized month cannot be recalculated and its attendance cannot change
    assert (await client.post("/api/payroll/generate", json={"month": MONTH}, headers=owner_headers)).status_code == 409
    res = await client.post("/api/attendance", json={"employee_id": emp_m, "date": f"{MONTH}-10", "status": "present"}, headers=owner_headers)
    assert res.status_code == 400

    pay = await client.post(f"/api/payroll/{run['id']}/pay", json={"wallet": "jazzcash"}, headers=owner_headers)
    assert pay.status_code == 200
    assert pay.json()["paid"] is True and pay.json()["status"] == "paid" and pay.json()["paid_wallet"] == "jazzcash"
    # A paid month can no longer be reopened
    assert (await client.post(f"/api/payroll/{run['id']}/reopen", headers=owner_headers)).status_code == 409

    ledger = (await client.get("/api/cashbook/ledger", headers=owner_headers)).json()
    salary = [e for e in ledger["entries"] if e["category"] == "salary"]
    assert len(salary) == 1 and salary[0]["amount"] == 34500.0 and salary[0]["payment_method"] == "jazzcash"


@pytest.mark.asyncio
async def test_leave_beyond_quota_is_unpaid_and_reopen(client: AsyncClient, owner_headers):
    emp = await _employee(client, owner_headers, "Asif", "monthly", 30000.0, casual=2, sick=1)

    # Owner records 3 casual leave days with a quota of 2 -> 2 paid, 1 unpaid
    res = await client.post(f"/api/employees/{emp}/leave-requests", json={
        "employee_id": emp, "leave_type": "casual", "start_date": f"{MONTH}-01", "end_date": f"{MONTH}-03",
        "reason": "Family wedding"}, headers=owner_headers)
    assert res.status_code == 200, res.text
    assert res.json()["paid_days"] == 2 and res.json()["unpaid_days"] == 1

    # Sick leave has its own quota
    sick = await _mark(client, owner_headers, emp, 4, "leave", leave_type="sick")
    assert sick["is_paid"] is True
    sick2 = await _mark(client, owner_headers, emp, 5, "leave", leave_type="sick")
    assert sick2["is_paid"] is False

    info = (await client.get(f"/api/employees/{emp}", headers=owner_headers)).json()
    assert info["remaining_casual_leaves"] == 0 and info["remaining_sick_leaves"] == 0

    await _fill_off(client, owner_headers, emp, {1, 2, 3, 4, 5})
    run = (await client.post("/api/payroll/generate", json={"month": MONTH}, headers=owner_headers)).json()
    line = run["lines"][0]
    assert line["paid_leave_days"] == 3 and line["unpaid_leave_days"] == 2
    assert line["calculated_salary"] == 28000.0  # 30000 - 1000 x 2 unpaid days

    fin = (await client.post(f"/api/payroll/{run['id']}/finalize", headers=owner_headers)).json()
    assert fin["status"] == "finalized"
    reopened = await client.post(f"/api/payroll/{run['id']}/reopen", headers=owner_headers)
    assert reopened.status_code == 200 and reopened.json()["status"] == "calculated"
    # Once reopened, attendance can be corrected and the month recalculated
    await _mark(client, owner_headers, emp, 6, "absent")
    again = (await client.post("/api/payroll/generate", json={"month": MONTH}, headers=owner_headers)).json()
    assert again["id"] == run["id"] and again["lines"][0]["calculated_salary"] == 27000.0
