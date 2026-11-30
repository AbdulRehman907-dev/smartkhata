"""Monthly customer statement: purchases by product, payments, running balance."""
from datetime import datetime, timedelta, timezone

import pytest  # type: ignore
from httpx import AsyncClient  # type: ignore

PKT = timezone(timedelta(hours=5))


async def _setup(client, h):
    rice = (await client.post("/api/products", json={"name": "Basmati Rice", "category": "Grocery", "unit": "kg",
                                                     "buying_price": 250, "selling_price": 320,
                                                     "current_stock": 100}, headers=h)).json()
    oil = (await client.post("/api/products", json={"name": "Cooking Oil", "category": "Grocery", "unit": "litre",
                                                    "buying_price": 400, "selling_price": 470,
                                                    "current_stock": 100}, headers=h)).json()
    cust = (await client.post("/api/customers", json={"name": "Muhammad Ali", "phone": "03001234567",
                                                      "opening_balance": 200}, headers=h)).json()
    return rice, oil, cust


@pytest.mark.asyncio
async def test_monthly_statement(client: AsyncClient, owner_headers):
    h = owner_headers
    rice, oil, cust = await _setup(client, h)

    # Credit sale: 5 kg rice (1600) + 1 oil (470) = 2070 on khata
    r = await client.post("/api/orders", json={"customer_id": cust["id"], "payment_method": "credit",
                                               "line_items": [{"product_id": rice["id"], "quantity": 5},
                                                              {"product_id": oil["id"], "quantity": 1}]}, headers=h)
    assert r.status_code in (200, 201), r.text
    # Partial sale: 2 kg rice (640), 240 paid, 400 on khata
    r = await client.post("/api/orders", json={"customer_id": cust["id"], "payment_method": "partial",
                                               "amount_paid_now": 240,
                                               "line_items": [{"product_id": rice["id"], "quantity": 2}]}, headers=h)
    assert r.status_code in (200, 201), r.text
    # Payment of 1000
    r = await client.post("/api/customers/payments", json={"customer_id": cust["id"], "amount": 1000}, headers=h)
    assert r.status_code in (200, 201), r.text

    month = datetime.now(PKT).strftime("%Y-%m")
    res = await client.get(f"/api/customers/{cust['id']}/statement?month={month}", headers=h)
    assert res.status_code == 200, res.text
    st = res.json()

    assert st["opening_balance"] == 200
    assert st["closing_balance"] == 200 + 2070 + 400 - 1000
    assert [e["type"] for e in st["entries"]] == ["sale", "sale", "payment"]
    assert st["entries"][-1]["balance"] == st["closing_balance"]
    assert st["entries"][0]["items"][0]["product_name"] == "Basmati Rice"
    assert st["totals"] == {"purchases": 2710, "paid_at_sale": 240, "debit": 2470, "credit": 1000,
                            "payments": 1000, "returns": 0}

    rice_row = next(p for p in st["products"] if p["product_name"] == "Basmati Rice")
    assert rice_row["quantity"] == 7
    assert rice_row["amount"] == 2240
    assert rice_row["on_credit"] == 1600 + 400   # all of sale 1, 400 of the 640 in sale 2
    assert rice_row["paid"] == 240


@pytest.mark.asyncio
async def test_statement_for_an_earlier_month_is_empty_and_carries_balance(client: AsyncClient, owner_headers):
    h = owner_headers
    _, _, cust = await _setup(client, h)
    last_year = f"{datetime.now(PKT).year - 1}-06"
    st = (await client.get(f"/api/customers/{cust['id']}/statement?month={last_year}", headers=h)).json()
    assert st["entries"] == [] and st["products"] == []
    assert st["opening_balance"] == st["closing_balance"]


@pytest.mark.asyncio
async def test_statement_rejects_bad_month_and_employees(client: AsyncClient, owner_headers, employee_headers):
    _, _, cust = await _setup(client, owner_headers)
    assert (await client.get(f"/api/customers/{cust['id']}/statement?month=nov", headers=owner_headers)).status_code == 400
    assert (await client.get(f"/api/customers/nope/statement?month=2026-11", headers=owner_headers)).status_code == 404
    assert (await client.get(f"/api/customers/{cust['id']}/statement?month=2026-11",
                             headers=employee_headers)).status_code == 403


# ── Voice (phone test 30 Nov 2026) ─────────────────────────────────────────────
from app.services.ai_service import _expand_digit_multipliers  # noqa: E402


@pytest.mark.parametrize("text,expected", [
    ("محمد علی کو 5 س کے چاول ادھار دو", "محمد علی کو 500 کے چاول ادھار دو"),
    ("Ali ko 5 sau ke chawal do", "Ali ko 500 ke chawal do"),
    ("2 hazar jama karo", "2000 jama karo"),
    ("2 kilo chawal", "2 kilo chawal"),          # untouched
    ("5 سال", "5 سال"),                            # 'س' inside a word is not 'سو'
])
def test_digit_multipliers(text, expected):
    assert _expand_digit_multipliers(text) == expected


@pytest.mark.asyncio
async def test_voice_500_ke_chawal_is_rupees_not_kilos(client: AsyncClient, owner_headers):
    h = owner_headers
    await _setup(client, h)
    res = (await client.post("/api/ai/intent", json={"text": "محمد علی کو 5 س کے چاول ادھار دو"}, headers=h)).json()
    assert res["intent"] == "create_order"
    assert res["entities"]["payment_method"] == "credit"
    assert abs(res["entities"]["estimated_total"] - 500) < 2   # Rs. 500 of rice, not 5 kg (Rs. 1600)


@pytest.mark.asyncio
async def test_voice_customer_record_shows_statement(client: AsyncClient, owner_headers):
    h = owner_headers
    _, _, cust = await _setup(client, h)
    res = (await client.post("/api/ai/intent", json={"text": "محمد علی کا ریکارڈ دو"}, headers=h)).json()
    assert res["intent"] == "check_balance"
    assert res["entities"]["customer_id"] == cust["id"]
    assert res["entities"]["statement_month"]
    assert "200" in res["reply"]
