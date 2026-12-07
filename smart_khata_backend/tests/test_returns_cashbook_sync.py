"""Returns, wallets, credit limits, and offline sync (SRS FR-03, FR-04, FR-08, FR-10, FR-13)."""
from datetime import datetime, timedelta, timezone

import pytest  # type: ignore
from httpx import AsyncClient  # type: ignore

TODAY = (datetime.now(timezone.utc) + timedelta(hours=5)).strftime("%Y-%m-%d")  # reports count Pakistan days


async def _setup(client, h, stock=20.0, price=100.0, buy=80.0, credit_limit=0.0):
    prod = (await client.post("/api/products", json={
        "name": "Sugar 1kg", "category": "Grocery", "unit": "kg",
        "buying_price": buy, "selling_price": price, "current_stock": stock}, headers=h)).json()
    cust = (await client.post("/api/customers", json={
        "name": "Muhammad Ali", "phone": "03119876543", "credit_limit": credit_limit}, headers=h)).json()
    return prod, cust


async def _balance(client, h, cid):
    return (await client.get(f"/api/customers/{cid}", headers=h)).json()["balance_due"]


async def _stock(client, h, pid):
    return (await client.get(f"/api/products/{pid}", headers=h)).json()["current_stock"]


@pytest.mark.asyncio
async def test_return_reduces_khata_then_refunds_remainder(client: AsyncClient, owner_headers):
    h = owner_headers
    prod, cust = await _setup(client, h)
    # Credit sale: 4 x 100 = 400, discount 40 -> total 360 on the khata
    order = (await client.post("/api/orders", json={
        "line_items": [{"product_id": prod["id"], "quantity": 4}], "discount": 40,
        "payment_method": "credit", "customer_id": cust["id"]}, headers=h)).json()
    assert order["invoice_no"] == 1
    # Customer pays 300 of it -> balance 60
    await client.post("/api/customers/payments", json={"customer_id": cust["id"], "amount": 300, "payment_method": "jazzcash"}, headers=h)
    assert await _balance(client, h, cust["id"]) == 60.0

    # Return 2 items: value = 2 x 100 x (1 - 40/400) = 180 -> 60 off the khata, 120 refunded in cash
    ret = await client.post(f"/api/orders/{order['id']}/returns", json={
        "order_id": order["id"], "lines": [{"product_id": prod["id"], "quantity": 2}],
        "refund_wallet": "cash", "client_id": "ret-1"}, headers=h)
    assert ret.status_code == 200, ret.text
    body = ret.json()
    assert body["total_value"] == 180.0 and body["credit_adjustment"] == 60.0 and body["cash_refund"] == 120.0
    assert await _balance(client, h, cust["id"]) == 0.0
    assert await _stock(client, h, prod["id"]) == 18.0  # 20 - 4 + 2

    # Same client_id is not applied twice; more than the remaining quantity is refused
    again = await client.post(f"/api/orders/{order['id']}/returns", json={
        "order_id": order["id"], "lines": [{"product_id": prod["id"], "quantity": 2}], "client_id": "ret-1"}, headers=h)
    assert again.status_code == 200 and await _stock(client, h, prod["id"]) == 18.0
    too_many = await client.post(f"/api/orders/{order['id']}/returns", json={
        "order_id": order["id"], "lines": [{"product_id": prod["id"], "quantity": 3}]}, headers=h)
    assert too_many.status_code == 400

    # History shows the return; cash book shows the refund and the JazzCash payment
    hist = (await client.get(f"/api/customers/{cust['id']}/history", headers=h)).json()
    assert any(e["type"] == "return" and e["amount"] == 60.0 for e in hist)
    ledger = (await client.get("/api/cashbook/ledger", headers=h)).json()
    assert ledger["wallet_balances"]["jazzcash"] == 300.0
    assert ledger["wallet_balances"]["cash"] == -120.0
    assert any(e["category"] == "refund" and e["amount"] == 120.0 for e in ledger["entries"])

    # Reports: revenue net of returns, COGS net of returned goods
    rep = (await client.get(f"/api/reports/summary?start_date={TODAY}&end_date={TODAY}", headers=h)).json()
    assert rep["total_revenue"] == 180.0          # 360 - 180
    assert rep["cost_of_goods_sold"] == 160.0     # (4 - 2) x 80


@pytest.mark.asyncio
async def test_returns_are_owner_only(client: AsyncClient, owner_headers, employee_headers):
    prod, _ = await _setup(client, owner_headers)
    order = (await client.post("/api/orders", json={
        "line_items": [{"product_id": prod["id"], "quantity": 1}], "payment_method": "cash"}, headers=employee_headers)).json()
    res = await client.post(f"/api/orders/{order['id']}/returns", json={
        "order_id": order["id"], "lines": [{"product_id": prod["id"], "quantity": 1}]}, headers=employee_headers)
    assert res.status_code == 403


@pytest.mark.asyncio
async def test_credit_limit_and_partial_rules(client: AsyncClient, owner_headers, employee_headers):
    prod, cust = await _setup(client, owner_headers, credit_limit=250.0)
    line = [{"product_id": prod["id"], "quantity": 3}]  # 300 > limit 250
    res = await client.post("/api/orders", json={"line_items": line, "payment_method": "credit", "customer_id": cust["id"]}, headers=employee_headers)
    assert res.status_code == 400 and "Credit limit" in res.json()["detail"]
    res = await client.post("/api/orders", json={"line_items": line, "payment_method": "credit", "customer_id": cust["id"]}, headers=owner_headers)
    assert res.status_code == 200  # owner may override
    bad = await client.post("/api/orders", json={"line_items": [{"product_id": prod["id"], "quantity": 1}],
                                                 "payment_method": "partial", "amount_paid_now": 0, "customer_id": cust["id"]}, headers=owner_headers)
    assert bad.status_code == 400
    ok = (await client.post("/api/orders", json={"line_items": [{"product_id": prod["id"], "quantity": 1}],
                                                 "payment_method": "partial", "amount_paid_now": 40, "wallet": "easypaisa",
                                                 "customer_id": cust["id"]}, headers=owner_headers)).json()
    assert ok["amount_added_to_khata"] == 60.0 and ok["wallet"] == "easypaisa" and ok["invoice_no"] == 2
    ledger = (await client.get("/api/cashbook/ledger", headers=owner_headers)).json()
    assert ledger["wallet_balances"]["easypaisa"] == 40.0


@pytest.mark.asyncio
async def test_expense_override_and_wallet_transfer(client: AsyncClient, owner_headers):
    h = owner_headers
    prod, _ = await _setup(client, h)
    await client.post("/api/orders", json={"line_items": [{"product_id": prod["id"], "quantity": 5}], "payment_method": "cash"}, headers=h)
    # Cash wallet now holds 500
    res = await client.post("/api/cashbook/expenses", json={"category": "utilities", "amount": 800, "payment_method": "cash", "note": "Bijli"}, headers=h)
    assert res.status_code == 409
    res = await client.post("/api/cashbook/expenses", json={"category": "utilities", "amount": 800, "payment_method": "cash", "note": "Bijli", "override": True}, headers=h)
    assert res.status_code == 200

    # Transfer more than the balance is refused; a valid one moves money without changing the total
    await client.post("/api/orders", json={"line_items": [{"product_id": prod["id"], "quantity": 10}], "payment_method": "cash"}, headers=h)
    before = (await client.get("/api/cashbook/ledger", headers=h)).json()
    assert (await client.post("/api/cashbook/transfers", json={"from_wallet": "cash", "to_wallet": "jazzcash", "amount": 5000}, headers=h)).status_code == 409
    assert (await client.post("/api/cashbook/transfers", json={"from_wallet": "cash", "to_wallet": "cash", "amount": 10}, headers=h)).status_code == 400
    t = await client.post("/api/cashbook/transfers", json={"from_wallet": "cash", "to_wallet": "jazzcash", "amount": 200}, headers=h)
    assert t.status_code == 200
    after = (await client.get("/api/cashbook/ledger", headers=h)).json()
    assert after["running_balance"] == before["running_balance"]
    assert after["wallet_balances"]["jazzcash"] == 200.0
    assert after["wallet_balances"]["cash"] == before["wallet_balances"]["cash"] - 200.0
    pair = [e for e in after["entries"] if e["category"] == "transfer"]
    assert len(pair) == 2

    # Transfers and purchases never count as expenses in profit
    rep = (await client.get(f"/api/reports/summary?start_date={TODAY}&end_date={TODAY}", headers=h)).json()
    assert rep["total_expenses"] == 800.0


@pytest.mark.asyncio
async def test_offline_khata_expense_and_return_sync(client: AsyncClient, owner_headers, employee_headers):
    h = owner_headers
    prod, cust = await _setup(client, h)
    order = (await client.post("/api/orders", json={
        "line_items": [{"product_id": prod["id"], "quantity": 2}], "payment_method": "credit", "customer_id": cust["id"]}, headers=h)).json()
    payload = {
        "khata_payments": [{"customer_id": cust["id"], "amount": 50, "payment_method": "cash", "client_id": "kp-1"}],
        "expenses": [{"category": "operations", "amount": 30, "payment_method": "cash", "note": "Chai", "client_id": "ex-1"}],
        "returns": [{"order_id": order["id"], "lines": [{"product_id": prod["id"], "quantity": 1}], "client_id": "rt-1"}],
    }
    first = (await client.post("/api/sync/push", json=payload, headers=h)).json()["results"]
    assert {r["entity_type"]: r["status"] for r in first} == {"khata_payment": "success", "expense": "success", "return": "success"}
    # Replaying the same queue (e.g. after a dropped connection) changes nothing
    second = (await client.post("/api/sync/push", json=payload, headers=h)).json()["results"]
    assert all(r["status"] == "duplicate" for r in second)
    assert await _balance(client, h, cust["id"]) == 50.0  # 200 - 50 payment - 100 return
    assert len((await client.get("/api/cashbook/expenses", headers=h)).json()) == 1

    # A record that fails validation is reported as failed with a reason
    bad = (await client.post("/api/sync/push", json={"khata_payments": [{"customer_id": "nope", "amount": 10, "client_id": "kp-2"}]}, headers=h)).json()["results"]
    assert bad[0]["status"] == "failed" and "not found" in bad[0]["message"]

    # Employees cannot push owner-only records
    emp = (await client.post("/api/sync/push", json={"expenses": [{"category": "misc", "amount": 5, "note": "x", "client_id": "ex-9"}]}, headers=employee_headers)).json()["results"]
    assert emp[0]["status"] == "failed"

    # Orders replayed from the queue report duplicates
    o = {"line_items": [{"product_id": prod["id"], "quantity": 1}], "payment_method": "cash", "client_id": "ord-1"}
    await client.post("/api/sync/push", json={"orders": [o]}, headers=h)
    rep = (await client.post("/api/sync/push", json={"orders": [o]}, headers=h)).json()["results"]
    assert rep[0]["status"] == "duplicate"
