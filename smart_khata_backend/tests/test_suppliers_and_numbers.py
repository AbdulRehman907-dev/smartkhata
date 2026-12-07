"""Supplier payments (SRS UC-02, FR-02) and spoken Urdu amounts (FR-14)."""
import pytest  # type: ignore
from httpx import AsyncClient  # type: ignore

from app.services.ai_service import _extract_amount


@pytest.mark.asyncio
async def test_supplier_purchase_payment_and_history(client: AsyncClient, owner_headers, employee_headers):
    h = owner_headers
    prod = (await client.post("/api/products", json={"name": "Ghee", "category": "G", "unit": "kg",
                                                     "buying_price": 400, "selling_price": 480, "current_stock": 5}, headers=h)).json()
    sup = (await client.post("/api/suppliers", json={"name": "Madina Wholesale", "phone": "0300"}, headers=h)).json()
    po = await client.post("/api/suppliers/purchase-orders", json={
        "supplier_id": sup["id"], "amount_paid_now": 1000, "wallet": "jazzcash",
        "line_items": [{"product_id": prod["id"], "quantity": 10, "unit_cost": 420}]}, headers=h)
    assert po.status_code == 200
    s = (await client.get(f"/api/suppliers/{sup['id']}", headers=h)).json()
    assert s["total_purchased"] == 4200 and s["total_paid"] == 1000 and s["balance_owed"] == 3200

    assert (await client.post(f"/api/suppliers/{sup['id']}/payments", json={"amount": 5000}, headers=h)).status_code == 400
    assert (await client.post(f"/api/suppliers/{sup['id']}/payments", json={"amount": 0}, headers=h)).status_code == 400
    assert (await client.post(f"/api/suppliers/{sup['id']}/payments", json={"amount": 10, "wallet": "gold"}, headers=h)).status_code == 400
    assert (await client.post("/api/suppliers/nope/payments", json={"amount": 10}, headers=h)).status_code == 404
    pay = await client.post(f"/api/suppliers/{sup['id']}/payments", json={"amount": 2000, "wallet": "cash", "client_id": "sp-1"}, headers=h)
    assert pay.status_code == 200 and pay.json()["new_balance_owed"] == 1200
    again = await client.post(f"/api/suppliers/{sup['id']}/payments", json={"amount": 2000, "wallet": "cash", "client_id": "sp-1"}, headers=h)
    assert again.status_code == 200
    s = (await client.get(f"/api/suppliers/{sup['id']}", headers=h)).json()
    assert s["balance_owed"] == 1200 and s["total_paid"] == 3000  # the repeated payment was not applied twice

    hist = (await client.get(f"/api/suppliers/{sup['id']}/history", headers=h)).json()
    assert [r["type"] for r in hist].count("purchase") == 1 and [r["type"] for r in hist].count("payment") == 1
    ledger = (await client.get("/api/cashbook/ledger", headers=h)).json()
    assert ledger["wallet_balances"]["jazzcash"] == -1000 and ledger["wallet_balances"]["cash"] == -2000
    # Supplier payments are not operating expenses in profit
    from datetime import datetime, timedelta, timezone
    today = (datetime.now(timezone.utc) + timedelta(hours=5)).strftime("%Y-%m-%d")  # reports count Pakistan days
    rep = (await client.get(f"/api/reports/summary?start_date={today}&end_date={today}", headers=h)).json()
    assert rep["total_expenses"] == 0
    assert (await client.post(f"/api/suppliers/{sup['id']}/payments", json={"amount": 10}, headers=employee_headers)).status_code == 403


@pytest.mark.parametrize("text,expected", [
    ("Muhammad Ali ne paanch sau JazzCash se diye", 500), ("panj sau", 500), ("saat sau", 700),
    ("pandrah sau", 1500), ("teen sau pachas", 350), ("ek hazar paanch sau", 1500), ("dhai sau", 250),
    ("saarhe saat sau", 750), ("dedh hazar", 1500), ("do hazar", 2000), ("ek lakh", 100000),
    ("Ali ne 500 rupay diye", 500), ("bijli ka bill dhai hazar", 2500), ("علی نے پانچ سو روپے دیے", 500),
    ("دو ہزار جمع کرو", 2000), ("Ali ko do kilo cheeni de do", 0), ("Ali ne paise diye", 0),
])
def test_spoken_urdu_amounts(text, expected):
    assert _extract_amount(text) == expected


@pytest.mark.asyncio
async def test_voice_payment_without_amount_asks_instead_of_guessing(client: AsyncClient, owner_headers):
    await client.post("/api/customers", json={"name": "Muhammad Ali", "phone": "03119876543"}, headers=owner_headers)
    res = (await client.post("/api/ai/intent", json={"text": "Muhammad Ali ne paise diye"}, headers=owner_headers)).json()
    assert res["intent"] == "record_payment" and not res.get("action_token")
    assert res.get("follow_up_prompt") == "ASK_AMOUNT"
