"""Security, tenant isolation, and voice-confirmation tests (SRS FR-01, FR-05, FR-06, 5.2)."""
from datetime import timedelta, datetime, timezone

import pytest  # type: ignore
from httpx import AsyncClient  # type: ignore

from app.auth.security import create_access_token


async def _product(client, headers, name="Sugar 1kg", stock=20.0, price=150.0):
    res = await client.post("/api/products", json={
        "name": name, "urdu_name": "چینی", "category": "Grocery", "unit": "kg",
        "buying_price": price - 20, "selling_price": price, "current_stock": stock,
    }, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


async def _customer(client, headers, name="Muhammad Ali", phone="03119876543"):
    res = await client.post("/api/customers", json={"name": name, "phone": phone}, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


# ---------------------------------------------------------------- auth ----

@pytest.mark.asyncio
async def test_register_cannot_create_employee_or_weak_password(client: AsyncClient):
    res = await client.post("/api/auth/register", json={
        "username": "sneaky", "password": "password123", "name": "X", "role": "employee"})
    assert res.status_code == 400
    res = await client.post("/api/auth/register", json={"username": "weak", "password": "short", "name": "X"})
    assert res.status_code == 400


@pytest.mark.asyncio
async def test_register_creates_shop_and_token_carries_it(client: AsyncClient):
    res = await client.post("/api/auth/register", json={
        "username": "shop_a", "password": "password123", "name": "Owner A", "store_name": "A Store"})
    assert res.status_code == 200
    body = res.json()
    assert body["role"] == "owner" and body["shop_id"] and body["store_name"] == "A Store"


@pytest.mark.asyncio
async def test_five_wrong_passwords_lock_the_account(client: AsyncClient):
    await client.post("/api/auth/register", json={"username": "lockme", "password": "password123", "name": "L"})
    for _ in range(5):
        res = await client.post("/api/auth/login", json={"username": "lockme", "password": "wrong-pass"})
        assert res.status_code == 401
    res = await client.post("/api/auth/login", json={"username": "lockme", "password": "password123"})
    assert res.status_code == 423


@pytest.mark.asyncio
async def test_disabled_account_is_refused(client: AsyncClient, owner_headers):
    from app.database import get_raw_database
    db = get_raw_database()
    await db["users"].update_one({"username": "owner_test"}, {"$set": {"is_active": False}})
    res = await client.get("/api/products", headers=owner_headers)
    assert res.status_code == 403


@pytest.mark.asyncio
async def test_tampered_token_is_rejected(client: AsyncClient):
    res = await client.get("/api/products", headers={"Authorization": "Bearer not.a.token"})
    assert res.status_code == 401


# ------------------------------------------------------ tenant isolation ----

@pytest.mark.asyncio
async def test_shops_never_see_each_others_data(client: AsyncClient, owner_headers, other_shop_headers):
    prod = await _product(client, owner_headers)
    cust = await _customer(client, owner_headers)

    # Lists are empty for the other shop
    assert (await client.get("/api/products", headers=other_shop_headers)).json() == []
    assert (await client.get("/api/customers", headers=other_shop_headers)).json() == []

    # Direct reads and writes of another shop's records are answered as not found
    assert (await client.get(f"/api/products/{prod['id']}", headers=other_shop_headers)).status_code == 404
    assert (await client.get(f"/api/customers/{cust['id']}", headers=other_shop_headers)).status_code == 404
    res = await client.put(f"/api/customers/{cust['id']}", json={"name": "Hacked"}, headers=other_shop_headers)
    assert res.status_code == 404
    res = await client.post("/api/orders", json={
        "line_items": [{"product_id": prod["id"], "quantity": 1}], "payment_method": "cash"},
        headers=other_shop_headers)
    assert res.status_code == 400  # product not found in this shop

    # The owner still sees their own records unchanged
    mine = (await client.get(f"/api/customers/{cust['id']}", headers=owner_headers)).json()
    assert mine["name"] == "Muhammad Ali"


@pytest.mark.asyncio
async def test_backup_from_another_shop_is_rejected(client: AsyncClient, owner_headers, other_shop_headers):
    await _product(client, owner_headers)
    data = (await client.get("/api/backup/export", headers=owner_headers)).json()
    assert data["checksum"] and data["shop_id"]
    res = await client.post("/api/backup/import", json=data, headers=other_shop_headers)
    assert res.status_code == 400
    data["products"][0]["selling_price"] = 1.0  # edited file
    res = await client.post("/api/backup/import", json=data, headers=owner_headers)
    assert res.status_code == 400


# ------------------------------------------------------ employee limits ----

@pytest.mark.asyncio
async def test_employee_is_refused_owner_only_functions(client: AsyncClient, owner_headers, employee_headers):
    prod = await _product(client, owner_headers)
    cust = await _customer(client, owner_headers)
    owner_only = [
        ("post", "/api/products", {"name": "X", "category": "c", "unit": "kg", "buying_price": 1, "selling_price": 2, "current_stock": 1}),
        ("post", "/api/products/adjust-stock", {"product_id": prod["id"], "quantity_change": 5, "reason": "x"}),
        ("delete", f"/api/products/{prod['id']}", None),
        ("get", "/api/suppliers", None),
        ("post", "/api/suppliers", {"name": "S", "phone": "0300"}),
        ("get", f"/api/customers/{cust['id']}", None),
        ("get", f"/api/customers/{cust['id']}/history", None),
        ("post", "/api/customers/payments", {"customer_id": cust["id"], "amount": 10}),
        ("post", "/api/customers", {"name": "New", "phone": "0300"}),
        ("get", "/api/reports/dashboard", None),
        ("get", "/api/forecast", None),
        ("get", "/api/cashbook/ledger", None),
        ("get", "/api/payroll", None),
        ("get", "/api/backup/export", None),
    ]
    for method, url, body in owner_only:
        kwargs = {"headers": employee_headers}
        if body is not None:
            kwargs["json"] = body
        res = await getattr(client, method)(url, **kwargs)
        assert res.status_code == 403, f"{method.upper()} {url} -> {res.status_code}"


@pytest.mark.asyncio
async def test_employee_can_sell_on_credit_without_seeing_balances(client: AsyncClient, owner_headers, employee_headers):
    prod = await _product(client, owner_headers)
    cust = await _customer(client, owner_headers)
    res = await client.post("/api/orders", json={
        "line_items": [{"product_id": prod["id"], "quantity": 2}], "payment_method": "credit",
        "customer_id": cust["id"]}, headers=employee_headers)
    assert res.status_code == 200, res.text

    listed = (await client.get("/api/customers", headers=employee_headers)).json()
    assert listed and all(c["balance_due"] == 0.0 for c in listed)
    owner_view = (await client.get(f"/api/customers/{cust['id']}", headers=owner_headers)).json()
    assert owner_view["balance_due"] == 300.0

    # Employees only see the orders they created
    await client.post("/api/orders", json={
        "line_items": [{"product_id": prod["id"], "quantity": 1}], "payment_method": "cash"}, headers=owner_headers)
    assert len((await client.get("/api/orders", headers=employee_headers)).json()) == 1


@pytest.mark.asyncio
async def test_employee_attendance_only_self_today_present(client: AsyncClient, owner_headers, employee_headers):
    emps = (await client.get("/api/employees", headers=owner_headers)).json()
    me = next(e for e in emps if e["name"] == "Bilal Cashier")
    other = (await client.post("/api/employees", json={
        "name": "Other Helper", "role_title": "Helper", "salary_type": "daily", "salary_rate": 1000,
        "phone": "0300"}, headers=owner_headers)).json()
    today = (datetime.now(timezone.utc) + timedelta(hours=5)).strftime("%Y-%m-%d")
    yesterday = (datetime.now(timezone.utc) + timedelta(hours=5) - timedelta(days=1)).strftime("%Y-%m-%d")

    ok = await client.post("/api/attendance", json={"employee_id": me["id"], "date": today, "status": "present"}, headers=employee_headers)
    assert ok.status_code == 200, ok.text
    for body in (
        {"employee_id": other["id"], "date": today, "status": "present"},
        {"employee_id": me["id"], "date": yesterday, "status": "present"},
        {"employee_id": me["id"], "date": today, "status": "absent"},
    ):
        res = await client.post("/api/attendance", json=body, headers=employee_headers)
        assert res.status_code == 403, body

    # Owner's entry wins over the employee's for the same day
    await client.post("/api/attendance", json={"employee_id": me["id"], "date": today, "status": "half_day"}, headers=owner_headers)
    await client.post("/api/attendance", json={"employee_id": me["id"], "date": today, "status": "present"}, headers=employee_headers)
    day = (await client.get(f"/api/attendance?date={today}", headers=owner_headers)).json()
    assert next(r for r in day if r["employee_id"] == me["id"])["status"] == "half_day"

    bad = await client.post("/api/attendance", json={"employee_id": me["id"], "date": today, "status": "maybe"}, headers=owner_headers)
    assert bad.status_code == 400


# ------------------------------------------------------------- voice ----

@pytest.mark.asyncio
async def test_voice_sale_needs_confirmation_and_repeats_create_new_orders(client: AsyncClient, owner_headers):
    await _product(client, owner_headers, name="Basmati Rice", stock=50, price=300)
    preview = (await client.post("/api/ai/intent", json={"text": "2 kilo chawal becho"}, headers=owner_headers)).json()
    assert preview["intent"] == "create_order" and preview["needs_confirmation"] and preview["action_token"]
    assert (await client.get("/api/orders", headers=owner_headers)).json() == []

    for _ in range(2):
        p = (await client.post("/api/ai/intent", json={"text": "2 kilo chawal becho"}, headers=owner_headers)).json()
        res = await client.post("/api/ai/confirm", json={"action_token": p["action_token"]}, headers=owner_headers)
        assert res.status_code == 200, res.text
    orders = (await client.get("/api/orders", headers=owner_headers)).json()
    assert len(orders) == 2  # two separate voice sales, none silently dropped
    stock = (await client.get("/api/products", headers=owner_headers)).json()[0]["current_stock"]
    assert stock == 46.0


@pytest.mark.asyncio
async def test_voice_confirmation_rules(client: AsyncClient, owner_headers, other_shop_headers):
    await _customer(client, owner_headers)
    p = (await client.post("/api/ai/intent", json={"text": "Muhammad Ali ne 500 rupay diye"}, headers=owner_headers)).json()
    # Another user's confirmation is refused
    res = await client.post("/api/ai/confirm", json={"action_token": p["action_token"]}, headers=other_shop_headers)
    assert res.status_code == 403
    # Expired confirmation is refused
    from app.auth.security import decode_access_token
    claims = decode_access_token(p["action_token"])
    claims.pop("exp")
    stale = create_access_token(claims, expires_delta=timedelta(seconds=-1))
    res = await client.post("/api/ai/confirm", json={"action_token": stale}, headers=owner_headers)
    assert res.status_code == 410
    # A normal login token cannot be used as a confirmation
    res = await client.post("/api/ai/confirm", json={"action_token": owner_headers["Authorization"].split()[1]}, headers=owner_headers)
    assert res.status_code == 410


@pytest.mark.asyncio
async def test_voice_employee_limited_to_permitted_intents(client: AsyncClient, owner_headers, employee_headers):
    await _product(client, owner_headers, name="Basmati Rice", stock=50, price=300)
    await _customer(client, owner_headers)
    for text in ("aaj ki sale kitni hui", "Muhammad Ali ka balance kitna hai", "Bijli ka bill 2000 rupay", "Muhammad Ali ne 500 rupay diye"):
        res = (await client.post("/api/ai/intent", json={"text": text}, headers=employee_headers)).json()
        assert res["refused"] is True and not res.get("action_token"), text
    ok = (await client.post("/api/ai/intent", json={"text": "chawal ka stock check karo"}, headers=employee_headers)).json()
    assert ok["intent"] == "check_stock" and not ok["refused"]
    sale = (await client.post("/api/ai/intent", json={"text": "2 kilo chawal becho"}, headers=employee_headers)).json()
    assert sale["intent"] == "create_order" and sale["action_token"]
