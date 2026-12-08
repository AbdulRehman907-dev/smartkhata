"""Voice commands pull out the right names, quantities and amounts (SRS FR-05, FR-14)."""
import pytest  # type: ignore
from httpx import AsyncClient  # type: ignore

from app.services.ai_service import _name_from_command, _extract_quantity_from_segment


@pytest.mark.parametrize("text,expected", [
    ("naya customer Bilal Ahmed add karo number 03121234567", "Bilal Ahmed"),
    ("naya product Lipton Chai add karo qeemat 350", "Lipton Chai"),
    ("نیا کسٹمر عمران خان شامل کرو", "عمران خان"),
    ("naya customer add karo", ""),
])
def test_name_from_command(text, expected):
    assert _name_from_command(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("cheeni ka stock 10 barha do", 10.0), ("do kilo cheeni", 2.0), ("aadha kilo daal", 0.5), ("teen packet doodh", 3.0),
])
def test_quantity_ignores_verb_do(text, expected):
    assert _extract_quantity_from_segment(text) == expected


async def _intent(client, h, text):
    return (await client.post("/api/ai/intent", json={"text": text}, headers=h)).json()


@pytest.mark.asyncio
async def test_voice_supplier_payment_uses_supplier_ledger(client: AsyncClient, owner_headers):
    h = owner_headers
    prod = (await client.post("/api/products", json={"name": "Ghee", "category": "G", "unit": "kg",
                                                     "buying_price": 400, "selling_price": 480, "current_stock": 5}, headers=h)).json()
    sup = (await client.post("/api/suppliers", json={"name": "Madina Traders", "phone": "0300"}, headers=h)).json()
    await client.post("/api/suppliers/purchase-orders", json={"supplier_id": sup["id"], "amount_paid_now": 0,
                      "line_items": [{"product_id": prod["id"], "quantity": 5, "unit_cost": 200}]}, headers=h)

    unknown = await _intent(client, h, "supplier Bashir Brothers ko teen sau ada karo")
    assert unknown["intent"] == "supplier_payment" and not unknown.get("action_token")
    too_much = await _intent(client, h, "Madina Traders ko paanch hazar de do")
    assert not too_much.get("action_token")
    no_amount = await _intent(client, h, "Madina Traders ko paise de do")
    assert no_amount.get("follow_up_prompt") == "ASK_AMOUNT"

    ok = await _intent(client, h, "Madina Traders ko teen sau de do")
    assert ok["entities"]["supplier_id"] == sup["id"] and ok.get("action_token")
    done = await client.post("/api/ai/confirm", json={"action_token": ok["action_token"]}, headers=h)
    assert done.status_code == 200
    s = (await client.get(f"/api/suppliers/{sup['id']}", headers=h)).json()
    assert s["balance_owed"] == 700 and s["total_paid"] == 300


@pytest.mark.asyncio
async def test_voice_add_customer_and_product_and_salary(client: AsyncClient, owner_headers, employee_headers):
    h = owner_headers
    cust = await _intent(client, h, "naya customer Bilal Ahmed add karo")
    assert cust["entities"] == {"name": "Bilal Ahmed", "phone": "", "address": "", "opening_balance": 0.0,
                                "credit_limit": 0.0, "type": "regular"}  # every detail the form has (8 Dec 2026)
    assert (await _intent(client, h, "naya customer add karo")).get("follow_up_prompt") == "ASK_NAME"

    prod = await _intent(client, h, "naya product Lipton Chai add karo qeemat 350")
    await client.post("/api/ai/confirm", json={"action_token": prod["action_token"]}, headers=h)
    created = [p for p in (await client.get("/api/products", headers=h)).json() if p["name"] == "Lipton Chai"]
    assert len(created) == 1 and created[0]["current_stock"] == 0

    emp = (await client.get("/api/employees", headers=h)).json()[0]["name"]
    # The salary amount comes from the month's finalized payroll (SRS Table 4.16), so it is never asked for.
    salary = await _intent(client, h, f"{emp} ki tankhwah de do")
    assert not salary.get("action_token") and salary.get("follow_up_prompt") is None and "Payroll" in salary["reply"]
    assert not (await _intent(client, h, "kisi ko tankhwah de do")).get("action_token")
