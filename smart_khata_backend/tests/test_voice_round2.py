"""Second to fourth rounds of voice commands broken on purpose (Dec 2026).

Each case here failed before its fix: a sale saved as cash that was on credit or part-paid,
a discount read as the price, two payments merged into one, stock added when it was to be
lowered or only looked at, another day's attendance marked as today, a supplier taken for a
customer, goods from a supplier added without their bill, two people taken as one, a report
for another period answered with today's figures, a payment said for an earlier day saved as
today's, broken goods offered as a sale, a sale after midnight counted on the day before, two
Confirm taps that both went through, or a plain command the classifier was not sure about.
The fifth round (7 Dec, from the phone) is English: a name said with an 's' ('alis balance'),
every customer's balance offered as a new customer, and 'noor paid 200 today' offered as an expense.
"""
from datetime import datetime, timedelta, timezone

import pytest  # type: ignore
import pytest_asyncio  # type: ignore
from httpx import AsyncClient  # type: ignore

from app.services.ai_service import _extract_amount, _extract_quantity_from_segment

PRODUCTS = [  # name, Urdu name, unit, price, stock
    ("Sugar", "چینی", "kg", 150, 100), ("Basmati Rice", "چاول", "kg", 300, 80),
    ("Tapal Danedar", "پتی", "kg", 1200, 10), ("Masoor Daal", "دال مسور", "kg", 320, 30),
    ("Chana Daal", "دال چنا", "kg", 280, 30), ("Cooking Oil", "تیل", "litre", 550, 50),
    ("Lux Soap", "صابن", "piece", 120, 60), ("Eggs", "انڈے", "piece", 25, 300), ("Atta", "آٹا", "kg", 120, 200),
    ("Coca Cola 1.5 Litre", "کوکا کولا", "piece", 180, 40), ("Pepsi 500ml", "پیپسی", "piece", 80, 50),
    ("Surf Excel 1kg", "سرف", "packet", 450, 20), ("Bread", "ڈبل روٹی", "piece", 150, 20),
    ("Salt", "نمک", "packet", 60, 40),
]
CUSTOMERS = [  # name, phone, opening balance
    ("Ali", "03001231500", 1200), ("Ali Raza", "03211234567", 800), ("Bilal Ahmed", "03051112223", 0),
    ("Noor Bibi", "03061234500", 400), ("Haji Rafiq", "03081234500", 2500),
]
EMPLOYEES = ["Bilal Cashier", "Ali Helper", "Imam Din"]  # Imam Din has left (inactive)
SUPPLIERS = [("Hamza Traders", "03111110000", 20000), ("Al-Noor Distributors", "03122220000", 5000),
             ("Rana Brothers", "03133330000", 0)]
SAL_MONTH = "2026-06"


@pytest_asyncio.fixture
async def shop(client: AsyncClient, owner_headers):
    h, ids = owner_headers, {}
    for name, urdu, unit, price, stock in PRODUCTS:
        r = await client.post("/api/products", json={"name": name, "urdu_name": urdu, "category": "G", "unit": unit,
                                                     "buying_price": price * 0.8, "selling_price": price,
                                                     "current_stock": stock}, headers=h)
        assert r.status_code == 200, r.text
        ids[name] = r.json()["id"]
    for name, phone, balance in CUSTOMERS:
        r = await client.post("/api/customers", json={"name": name, "phone": phone, "opening_balance": balance}, headers=h)
        assert r.status_code in (200, 201), r.text
        ids[name] = r.json()["id"]
    for name in EMPLOYEES:
        r = await client.post("/api/employees", json={"name": name, "role_title": "Staff", "salary_type": "monthly",
                                                      "salary_rate": 25000, "phone": "0300"}, headers=h)
        assert r.status_code == 200, r.text
        ids[name] = r.json()["id"]
    assert (await client.post(f"/api/employees/{ids['Imam Din']}/deactivate", headers=h)).status_code == 200
    for name, phone, owed in SUPPLIERS:
        r = await client.post("/api/suppliers", json={"name": name, "phone": phone}, headers=h)
        assert r.status_code == 200, r.text
        ids[name] = r.json()["id"]
        if owed:
            po = await client.post("/api/suppliers/purchase-orders", json={
                "supplier_id": ids[name], "line_items": [{"product_id": ids["Salt"], "quantity": owed / 50,
                                                          "unit_cost": 50}], "amount_paid_now": 0}, headers=h)
            assert po.status_code == 200, po.text
    return ids


async def _say(client, h, text):
    r = await client.post("/api/ai/intent", json={"text": text}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _confirm(client, h, res):
    return await client.post("/api/ai/confirm", json={"action_token": res["action_token"]}, headers=h)


async def _balance(client, h, customer_id):
    return (await client.get(f"/api/customers/{customer_id}", headers=h)).json()["balance_due"]


def _blocked(res):
    return not res.get("action_token") and res["ok"] is False


# ── Numbers and units ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("text,expected", [
    ("1/2 kilo cheeni", 0.5), ("½ kilo cheeni", 0.5), ("1 1/2 kilo atta", 1.5), ("3/4 kilo cheeni", 0.75),
    ("200g patti", 0.2), ("200 g patti", 0.2), ("1l tel", 1.0), ("2 ltrs tel", 2.0), ("1 dz ande", 12.0),
])
def test_fractions_and_short_units(text, expected):
    """'1/2 kilo' was read as 2 kilo and '200g' as 200 kilo."""
    assert _extract_quantity_from_segment(text) == pytest.approx(expected)


@pytest.mark.parametrize("text,expected", [
    ("Ali ne 2k diye", 2000), ("Ali ne 1.5k diye", 1500), ("Ali ne 2 lakhs diye", 200_000), ("Ali ne 3 lacs diye", 300_000),
])
def test_k_and_lakhs_are_amounts(text, expected):
    """'2k' was read as Rs. 2."""
    assert _extract_amount(text) == expected


# ── Sales ──────────────────────────────────────────────────────────────────────
SALES = [  # what is said, lines shown, total
    ("1/2 kilo cheeni becho", ["0.5 kg Sugar"], 75),
    ("200g patti becho", ["0.2 kg Tapal Danedar"], 240),
    # several products without "aur"
    ("2 kilo cheeni 1 kilo chawal do", ["2 kg Sugar", "1 kg Basmati Rice"], 600),
    ("cheeni 2 kilo chawal 3 kilo", ["2 kg Sugar", "3 kg Basmati Rice"], 1200),
    ("2 kilo cheeni 1 litre tel 6 ande do", ["2 kg Sugar", "1 litre Cooking Oil", "6 piece Eggs"], 1000),
    ("2 کلو چینی 1 کلو چاول دو", ["2 kg Sugar", "1 kg Basmati Rice"], 600),
    # the classifier was unsure of these plain sales
    ("2 sabun do", ["2 piece Lux Soap"], 240), ("teen sabun do", ["3 piece Lux Soap"], 360),
    ("do sabun do", ["2 piece Lux Soap"], 240), ("cheeni 2", ["2 kg Sugar"], 300),
    ("2 Coca Cola do", ["2 piece Coca Cola 1.5 Litre"], 360),
    ("آدھا کلو چینی دو", ["0.5 kg Sugar"], 75), ("ڈیڑھ کلو آٹا دو", ["1.5 kg Atta"], 180),
    ("ایک لیٹر تیل دو", ["1 litre Cooking Oil"], 550), ("300 ka tel do", ["0.55 litre Cooking Oil"], 300),
    ("2 kilo cheeni ka bill banao", ["2 kg Sugar"], 300), ("5 kilo cheeni 10 percent off", ["5 kg Sugar"], 675),
    # a number or unit in the product's own name is not the quantity
    ("2 Coca Cola 1.5 litre do", ["2 piece Coca Cola 1.5 Litre"], 360), ("Pepsi 500ml 3 do", ["3 piece Pepsi 500ml"], 240),
    ("Surf Excel 1 kilo wala ek packet do", ["1 packet Surf Excel 1kg"], 450),
    ("ek double roti do", ["1 piece Bread"], 150),
    # a discount is not the price
    ("5 kilo cheeni do 100 rupay chhod do", ["5 kg Sugar"], 650), ("5 kilo cheeni do 100 ki riayat", ["5 kg Sugar"], 650),
    # a rate per unit, or the price of all of it
    ("2 kilo cheeni 140 rupay kilo", ["2 kg Sugar"], 280), ("2 kilo cheeni 140 ka kilo", ["2 kg Sugar"], 280),
    ("2 kilo cheeni 140 rupay kilo ke hisaab se", ["2 kg Sugar"], 280), ("2 kilo cheeni 280 mein", ["2 kg Sugar"], 280),
    ("2 kilo cheeni 160 rupay kilo", ["2 kg Sugar"], 300),  # never above the list price
]


@pytest.mark.parametrize("text,items,total", SALES)
@pytest.mark.asyncio
async def test_sale_lines_and_total(client: AsyncClient, owner_headers, shop, text, items, total):
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "create_order" and res.get("action_token"), (text, res["intent"], res["reply"])
    assert res["entities"]["items"] == items, text
    assert res["entities"]["estimated_total"] == pytest.approx(total), text


@pytest.mark.asyncio
async def test_discount_said_as_let_go_is_saved_as_a_discount(client: AsyncClient, owner_headers, shop):
    """'100 rupay chhod do' proposed a sale of Rs. 100 with a Rs. 650 discount."""
    res = await _say(client, owner_headers, "5 kilo cheeni do 100 rupay chhod do")
    assert res["entities"]["discount"] == 100
    assert (await _confirm(client, owner_headers, res)).status_code == 200
    order = (await client.get("/api/orders", headers=owner_headers)).json()[0]
    assert order["total_amount"] == 650 and order["discount"] == 100


@pytest.mark.parametrize("text", [
    "Ali ke naam 2 kilo cheeni likh do", "Ali ka 2 kilo cheeni likh lo", "Ali ko 2 kilo cheeni do paise baad mein",
    "Ali ko 2 kilo cheeni do, paise kal dega", "Ali ko 2 kilo cheeni di paise nahi diye",
])
@pytest.mark.asyncio
async def test_unpaid_sale_goes_on_the_khata(client: AsyncClient, owner_headers, shop, text):
    """These were saved as cash sales, or refused as 'later'."""
    res = await _say(client, owner_headers, text)
    assert res.get("action_token"), (text, res["reply"])
    assert res["entities"]["payment_method"] == "credit" and res["entities"]["customer"] == "Ali", text


@pytest.mark.asyncio
async def test_khata_sale_of_two_products_without_aur(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "Ali ko cheeni 2 kilo chawal 1 kilo udhaar")
    assert res["entities"]["items"] == ["2 kg Sugar", "1 kg Basmati Rice"]
    assert res["entities"]["payment_method"] == "credit"


@pytest.mark.asyncio
async def test_put_on_the_khata_is_not_daal_the_lentil(client: AsyncClient, owner_headers, shop):
    """'daal do' (put it) next to a product was split off as a second product, daal (lentils)."""
    res = await _say(client, owner_headers, "2 kilo cheeni Ali ke khate mein daal do")
    assert res.get("action_token"), res["reply"]
    assert (res["entities"]["items"], res["entities"]["payment_method"]) == (["2 kg Sugar"], "credit")


@pytest.mark.parametrize("text", ["5 kilo cheeni kharab ho gayi", "2 kilo cheeni zaya ho gayi"])
@pytest.mark.asyncio
async def test_spoiled_goods_are_not_a_sale(client: AsyncClient, owner_headers, shop, text):
    res = await _say(client, owner_headers, text)
    assert _blocked(res) and "Inventory" in res["reply"], (text, res["reply"])


@pytest.mark.parametrize("text", ["2 kilo cheeni likh do", "Ali kal 2 kilo cheeni lega paise baad mein dega"])
@pytest.mark.asyncio
async def test_unclear_khata_sale_is_not_proposed(client: AsyncClient, owner_headers, shop, text):
    res = await _say(client, owner_headers, text)
    assert _blocked(res), (text, res["reply"])


@pytest.mark.parametrize("text,paid", [
    ("Ali ko 5 kilo cheeni di 500 diye baqi udhaar", 500),
    ("Ali ko 5 kilo cheeni udhaar di, 500 cash diye", 500),
    ("Ali ko 5 kilo cheeni di, 250 baqi likh do", 500),
    ("Ali ko 5 kilo cheeni di 500 rupay diye baqi udhaar", 500),
])
@pytest.mark.asyncio
async def test_part_paid_sale_puts_only_the_rest_on_the_khata(client: AsyncClient, owner_headers, shop, text, paid):
    """Saved as a full khata sale of Rs. 750 (or refused), though Rs. 500 was paid."""
    h = owner_headers
    res = await _say(client, h, text)
    assert res["intent"] == "create_order" and res.get("action_token"), (text, res["reply"])
    e = res["entities"]
    assert (e["payment_method"], e["paid_now"], e["estimated_total"]) == ("partial", paid, 750), text
    before = await _balance(client, h, shop["Ali"])
    assert (await _confirm(client, h, res)).status_code == 200
    assert await _balance(client, h, shop["Ali"]) == pytest.approx(before + 750 - paid)
    order = (await client.get("/api/orders", headers=h)).json()[0]
    assert (order["payment_method"], order["amount_paid_now"]) == ("partial", paid)


@pytest.mark.asyncio
async def test_part_paid_sale_without_a_customer_asks_whose_khata(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "5 kilo cheeni di 500 diye baqi udhaar")
    assert _blocked(res) and res["follow_up_prompt"] == "ASK_NAME", res["reply"]


@pytest.mark.asyncio
async def test_paying_more_than_the_bill(client: AsyncClient, owner_headers, shop):
    walk_in = await _say(client, owner_headers, "5 kilo cheeni di 1000 diye")
    assert walk_in.get("action_token") and walk_in["entities"]["payment_method"] == "cash"
    assert "250" in walk_in["confirm_message"]  # the change to give back
    # a customer paying more than the bill may mean part of it is for the khata: say it separately
    khata = await _say(client, owner_headers, "Ali ko 5 kilo cheeni di 1000 diye")
    assert _blocked(khata), khata["reply"]


@pytest.mark.asyncio
async def test_customer_who_came_and_took_goods_is_a_sale(client: AsyncClient, owner_headers, shop):
    """'Ali aaya aur 2 kilo cheeni le gaya' proposed adding 2 kg to stock."""
    res = await _say(client, owner_headers, "Ali aaya aur 2 kilo cheeni le gaya")
    assert res["intent"] == "create_order" and res["entities"]["customer"] == "Ali"
    assert res["entities"]["items"] == ["2 kg Sugar"]


# ── Payments ───────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text,amount", [
    ("Ali ne udhaar ke 500 diye", 500), ("Ali ne 500 udhaar wapas kiya", 500), ("Ali ne apna udhaar chuka diya 1200", 1200),
    ("Ali ne 500 ka udhaar utara", 500), ("علی نے ادھار کے 500 واپس کیے", 500),
])
@pytest.mark.asyncio
async def test_paying_back_udhaar_is_a_payment(client: AsyncClient, owner_headers, shop, text, amount):
    """Refused as 'this sounds like credit' or 'returns are recorded from the order screen'."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "record_payment" and res.get("action_token"), (text, res["reply"])
    assert (res["entities"]["person"], res["entities"]["amount"]) == ("Ali", amount), text


@pytest.mark.parametrize("text", ["Ali ne udhaar liya 500", "Ali ne 2 kilo cheeni wapas ki", "Ali ko 500 wapas kiye"])
@pytest.mark.asyncio
async def test_taking_credit_or_returning_goods_is_not_a_payment(client: AsyncClient, owner_headers, shop, text):
    res = await _say(client, owner_headers, text)
    assert _blocked(res), (text, res["reply"])


@pytest.mark.asyncio
async def test_money_from_a_customer_is_not_a_supplier_payment(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "Haji sahab ne 1000 diye")
    assert res["intent"] == "record_payment" and res.get("action_token"), res["reply"]
    assert (res["entities"]["person"], res["entities"]["amount"]) == ("Haji Rafiq", 1000)


@pytest.mark.parametrize("text", [
    "Ali ne 500 aur Raza ne 300 diye", "Ali ne 500 aur 300 diye", "Ali ne 300 cash aur 200 jazzcash diye",
    "Ali ne 500 diye 300 cash 200 jazzcash", "bijli ka bill 2000 aur gas ka bill 1200",
    "Hamza Traders ko 5000 aur Rana ko 1000 diye", "Ali aur Raza ne 500 diye",
])
@pytest.mark.asyncio
async def test_two_payments_in_one_command_are_not_merged(client: AsyncClient, owner_headers, shop, text):
    """One of the amounts (or a third person, 'Ali Raza') was recorded and the rest dropped."""
    res = await _say(client, owner_headers, text)
    assert _blocked(res), (text, res["reply"])


@pytest.mark.asyncio
async def test_balance_left_is_not_a_second_payment(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "Ali ne 500 diye, ab 700 baqi hain")
    assert res.get("action_token") and res["entities"]["amount"] == 500


@pytest.mark.parametrize("text", ["Ali ne 500 maange", "agar Ali 500 de to likh lena"])
@pytest.mark.asyncio
async def test_asking_for_money_or_a_condition_is_not_a_payment(client: AsyncClient, owner_headers, shop, text):
    res = await _say(client, owner_headers, text)
    assert _blocked(res), (text, res["reply"])


# ── Suppliers ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text,supplier,amount,wallet", [
    ("Hamza ko 5000 ada kiye", "Hamza Traders", 5000, "cash"),
    ("Al-Noor ko 2000 jazzcash se diye", "Al-Noor Distributors", 2000, "jazzcash"),
    ("Hamza Traders ko 5000 bheje jazzcash se", "Hamza Traders", 5000, "jazzcash"),
])
@pytest.mark.asyncio
async def test_money_to_a_supplier_is_a_supplier_payment(client: AsyncClient, owner_headers, shop, text, supplier,
                                                         amount, wallet):
    """Taken for money given to a customer (Noor Bibi), or 'say again'."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "supplier_payment" and res.get("action_token"), (text, res["reply"])
    e = res["entities"]
    assert (e["supplier"], e["amount"], e["payment_method"]) == (supplier, amount, wallet), text


@pytest.mark.parametrize("text", ["Hamza Traders ka kitna dena hai", "Hamza ka hisaab batao"])
@pytest.mark.asyncio
async def test_supplier_balance_is_answered(client: AsyncClient, owner_headers, shop, text):
    """Answered "No customer called 'Traders'"."""
    res = await _say(client, owner_headers, text)
    assert "20000" in res["reply"] and res["ok"] is True, (text, res["reply"])


# ── Stock ──────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text", [
    "cheeni ka stock 5 kilo kam karo", "cheeni ka stock 40 kilo kar do", "cheeni ka stock 40 kilo set karo",
    "cheeni stock mein add karo",
])
@pytest.mark.asyncio
async def test_stock_is_only_added_when_adding_is_said_with_a_quantity(client: AsyncClient, owner_headers, shop, text):
    """Each of these proposed adding stock (5 kg, 40 kg, or 1 kg nobody said)."""
    res = await _say(client, owner_headers, text)
    assert _blocked(res), (text, res["reply"])


@pytest.mark.asyncio
async def test_asking_to_see_stock_is_a_stock_check(client: AsyncClient, owner_headers, shop):
    """'چینی کا اسٹاک بتاؤ' proposed adding 1 kg."""
    res = await _say(client, owner_headers, "چینی کا اسٹاک بتاؤ")
    assert res["intent"] == "check_stock" and res["entities"]["products"] == ["Sugar"]


@pytest.mark.asyncio
async def test_goods_arriving_are_added_to_stock(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "2 bori atta aayi hai")
    assert res["intent"] == "add_stock" and res["entities"]["items"] == ["Atta: +100 kg"], res["reply"]


# ── Customers and products ─────────────────────────────────────────────────────
@pytest.mark.parametrize("text,person", [("Raza ka khata", "Ali Raza"), ("Noor ka khata", "Noor Bibi")])
@pytest.mark.asyncio
async def test_known_customers_khata_is_shown_not_added_again(client: AsyncClient, owner_headers, shop, text, person):
    """Proposed adding a new customer 'Raza' / 'Noor'."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "check_balance" and res["entities"]["person"] == person, (text, res["reply"])


@pytest.mark.parametrize("text,name", [
    ("naya customer banao jiska naam Ahmed hai", "Ahmed"), ("add new customer named Ahmed Khan", "Ahmed Khan"),
])
@pytest.mark.asyncio
async def test_new_customer_name_without_filler_words(client: AsyncClient, owner_headers, shop, text, name):
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "add_customer" and res["entities"]["name"] == name


@pytest.mark.asyncio
async def test_new_customer_like_an_existing_one_is_flagged(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "naya customer Raza add karo")
    assert res.get("action_token") and "Ali Raza" in res["confirm_message"]


@pytest.mark.parametrize("text,change", [("customer ne 5000 diye bill 3200 hai", 1800), ("500 ka note 230 ka saman", 270)])
@pytest.mark.asyncio
async def test_change_is_worked_out(client: AsyncClient, owner_headers, shop, text, change):
    """The first proposed adding a customer called 'bill'."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "calculate_change" and res["entities"]["change"] == change, (text, res["reply"])


@pytest.mark.asyncio
async def test_new_product_price_per_unit(client: AsyncClient, owner_headers, shop):
    """'Nimco 100 rupay kilo' asked for the price again."""
    res = await _say(client, owner_headers, "naya item Nimco 100 rupay kilo")
    assert res.get("action_token") and (res["entities"]["price"], res["entities"]["unit"]) == (100, "kg")


@pytest.mark.asyncio
async def test_existing_product_is_not_added_twice(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "naya product cheeni 150 rupay kilo")
    assert _blocked(res) and "Sugar" in res["reply"], res["reply"]


# ── Attendance ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text", [
    "Bilal ki kal ki hazri lagao", "Bilal ki parson ki hazri", "Bilal aaj nahi aaya kya", "kal Bilal nahi aaya tha",
    "Bilal 5 tarikh ko nahi aaya tha",
])
@pytest.mark.asyncio
async def test_attendance_only_for_today_and_never_from_a_question(client: AsyncClient, owner_headers, shop, text):
    """Marked today's attendance for another day, or from a question."""
    res = await _say(client, owner_headers, text)
    assert _blocked(res), (text, res["reply"])


@pytest.mark.parametrize("text,status", [("Bilal late aaya", "present"), ("Bilal aaj nahi aaya", "absent")])
@pytest.mark.asyncio
async def test_attendance_said_plainly(client: AsyncClient, owner_headers, shop, text, status):
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "mark_attendance" and res.get("action_token"), (text, res["reply"])
    assert (res["entities"]["person"], res["entities"]["status"]) == ("Bilal Cashier", status)


@pytest.mark.asyncio
async def test_employee_who_left_is_not_stock(client: AsyncClient, owner_headers, shop):
    """'Imam Din aaya' proposed a stock addition."""
    res = await _say(client, owner_headers, "Imam Din aaya")
    assert res["intent"] == "mark_attendance" and "inactive" in res["reply"]


@pytest.mark.asyncio
async def test_employee_marks_own_arrival(client: AsyncClient, employee_headers):
    res = await _say(client, employee_headers, "main aaj aa gaya hoon")
    assert res["intent"] == "mark_attendance" and res.get("action_token"), res["reply"]
    assert (res["entities"]["person"], res["entities"]["status"]) == ("Bilal Cashier", "present")


# ── Salary ─────────────────────────────────────────────────────────────────────
async def _finalized_payroll(client, h, shop):
    for name in ("Bilal Cashier", "Ali Helper"):
        for d in range(1, 31):
            r = await client.post("/api/attendance", json={"employee_id": shop[name], "date": f"{SAL_MONTH}-{d:02d}",
                                                           "status": "present"}, headers=h)
            assert r.status_code == 200, r.text
    run = (await client.post("/api/payroll/generate", json={"month": SAL_MONTH}, headers=h)).json()
    assert (await client.post(f"/api/payroll/{run['id']}/finalize", headers=h)).status_code == 200


@pytest.mark.asyncio
async def test_salary_advance_is_not_given_by_voice(client: AsyncClient, owner_headers, shop):
    """Answered about customer Bilal Ahmed; with a finalized month it could pay that month as an 'advance'."""
    await _finalized_payroll(client, owner_headers, shop)
    for text in ("Bilal ko 5000 advance do", "Bilal ko 25000 advance do"):
        res = await _say(client, owner_headers, text)
        assert res["intent"] == "pay_salary" and _blocked(res), (text, res["reply"])
        assert "Bilal Ahmed" not in res["reply"] and "Payroll" in res["reply"], (text, res["reply"])


@pytest.mark.asyncio
async def test_salary_question_is_answered_from_payroll(client: AsyncClient, owner_headers, shop):
    await _finalized_payroll(client, owner_headers, shop)
    res = await _say(client, owner_headers, "Bilal ki tankhwah kitni bani")
    assert not res.get("action_token") and "25000" in res["reply"] and res["ok"] is True, res["reply"]


# ── Reports, expenses ──────────────────────────────────────────────────────────
def _pk_today():
    return datetime.now(timezone(timedelta(hours=5))).date()


@pytest.mark.asyncio
async def test_report_for_another_period_is_not_todays(client: AsyncClient, owner_headers, shop):
    """'is hafte' / 'pichle mahine' / 'kal' got today's summary."""
    today = _pk_today()
    first = today.replace(day=1)
    last_month_end = first - timedelta(days=1)
    for text, start, end in (
        ("is hafte ki sale batao", today - timedelta(days=today.weekday()), today),
        ("is mahine ki sale kitni hui", first, today),
        ("pichle mahine ki sale", last_month_end.replace(day=1), last_month_end),
        ("kal ki sale kitni thi", today - timedelta(days=1), today - timedelta(days=1)),
    ):
        res = await _say(client, owner_headers, text)
        assert res["intent"] == "run_report" and "آج کا" not in res["reply"], (text, res["reply"])
        assert (res["entities"]["start_date"], res["entities"]["end_date"]) == (start.isoformat(), end.isoformat()), text


@pytest.mark.parametrize("text,intent", [("aaj kitna kamaya", "run_report"), ("kaun sa maal kam hai", "restock_list")])
@pytest.mark.asyncio
async def test_plain_report_questions(client: AsyncClient, owner_headers, shop, text, intent):
    res = await _say(client, owner_headers, text)
    assert res["intent"] == intent, (text, res["intent"])


@pytest.mark.parametrize("text,category,amount", [
    ("bijli ka bill 2000", "utilities", 2000), ("dukan ki marammat 1500", "operations", 1500),
])
@pytest.mark.asyncio
async def test_expense_said_without_a_verb(client: AsyncClient, owner_headers, shop, text, category, amount):
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "add_expense" and res.get("action_token"), (text, res["reply"])
    assert (res["entities"]["category"], res["entities"]["amount"]) == (category, amount)


# ── Round 3 ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text", ["Ali ko 2 kilo cheeni chahiye", "Hamza ko 5000 dene chahiye"])
@pytest.mark.asyncio
async def test_what_someone_needs_is_not_recorded(client: AsyncClient, owner_headers, shop, text):
    """'Ali ko 2 kilo cheeni chahiye' (Ali needs 2 kg) was proposed as a sale."""
    res = await _say(client, owner_headers, text)
    assert not res.get("action_token"), (text, res["reply"])


@pytest.mark.asyncio
async def test_k_typed_for_ke_is_the_amount_spent(client: AsyncClient, owner_headers, shop):
    """'500 k chawal' (500 ke chawal) was read as 500 kilo; the rounding of 1.67 kg showed as a Rs. 1 discount."""
    res = await _say(client, owner_headers, "500 k chawal do")
    assert res.get("action_token"), res["reply"]
    assert (res["entities"]["items"], res["entities"]["estimated_total"]) == (["1.67 kg Basmati Rice"], 500)
    assert "رعایت" not in res["confirm_message"], res["confirm_message"]


@pytest.mark.asyncio
async def test_goods_put_in_stock_with_jama_are_added_not_sold(client: AsyncClient, owner_headers, shop):
    """'50 kilo cheeni jama karo' was proposed as a cash sale of 50 kg."""
    res = await _say(client, owner_headers, "50 kilo cheeni jama karo")
    assert res["intent"] == "add_stock" and res["entities"]["items"] == ["Sugar: +50 kg"], res["reply"]
    pay = await _say(client, owner_headers, "Ali ne 500 jama karwaye")  # money deposited is still a payment
    assert pay["intent"] == "record_payment" and pay["entities"]["amount"] == 500


@pytest.mark.parametrize("text,customer", [
    ("Ali ko 2 kilo cheeni di bill likh do", "Ali"), ("2 kilo cheeni ki parchi likh do", "Walk-in Customer"),
])
@pytest.mark.asyncio
async def test_writing_a_bill_is_not_writing_on_the_khata(client: AsyncClient, owner_headers, shop, text, customer):
    """'bill likh do' (write the bill) was taken as 'likh do' (put it on the khata)."""
    res = await _say(client, owner_headers, text)
    assert res.get("action_token"), (text, res["reply"])
    assert (res["entities"]["customer"], res["entities"]["payment_method"]) == (customer, "cash"), text


@pytest.mark.asyncio
async def test_a_few_rupees_with_a_kind_of_expense_is_not_an_expense(client: AsyncClient, owner_headers, shop):
    """'chai 2' was proposed as a Rs. 2 expense."""
    res = await _say(client, owner_headers, "chai 2")
    assert res["intent"] != "add_expense", res["reply"]


@pytest.mark.asyncio
async def test_stock_running_short_is_not_a_sale_but_a_discount_is(client: AsyncClient, owner_headers, shop):
    short = await _say(client, owner_headers, "cheeni 2 kilo kam hai")
    assert short["intent"] == "check_stock" and not short.get("action_token"), short["reply"]
    sale = await _say(client, owner_headers, "2 kilo cheeni 20 kam")  # "20 kam" is Rs. 20 off
    assert sale.get("action_token"), sale["reply"]
    assert (sale["entities"]["estimated_total"], sale["entities"]["discount"]) == (280, 20)


@pytest.mark.asyncio
async def test_money_said_to_have_come_from_a_customer_is_a_payment(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "Ali ka 500 aa gaya")
    assert res["intent"] == "record_payment" and res.get("action_token"), res["reply"]
    assert (res["entities"]["person"], res["entities"]["amount"]) == ("Ali", 500)


@pytest.mark.asyncio
async def test_paying_a_supplier_said_in_english(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "paid Hamza Traders 5000")
    assert res["intent"] == "supplier_payment" and res.get("action_token"), res["reply"]
    assert (res["entities"]["supplier"], res["entities"]["amount"]) == ("Hamza Traders", 5000)


@pytest.mark.parametrize("text,items", [("give 2 soaps", ["2 piece Lux Soap"]), ("ek darjan ande", ["12 piece Eggs"])])
@pytest.mark.asyncio
async def test_plain_sales_in_english_or_without_a_verb(client: AsyncClient, owner_headers, shop, text, items):
    """'soaps' matched no product; 'ek darjan ande' was refused as a stock change."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "create_order" and res.get("action_token"), (text, res["reply"])
    assert res["entities"]["items"] == items, text


@pytest.mark.asyncio
async def test_todays_expenses_are_answered(client: AsyncClient, owner_headers, shop):
    """'aaj ka kharcha kitna hai' was refused as a question about adding an expense."""
    h = owner_headers
    spent = await _say(client, h, "dukan ki marammat 1500")
    assert (await _confirm(client, h, spent)).status_code == 200
    res = await _say(client, h, "aaj ka kharcha kitna hai")
    assert res["intent"] == "run_report" and res["ok"] is True, res["reply"]
    assert res["entities"]["total_expenses"] == 1500 and res["entities"]["start_date"] == _pk_today().isoformat()


@pytest.mark.asyncio
async def test_report_for_this_year_or_days_ago(client: AsyncClient, owner_headers, shop):
    """'is saal' and '2 din pehle' got today's summary."""
    today = _pk_today()
    for text, start, end in (
        ("is saal ki sale", today.replace(month=1, day=1), today),
        ("pichle saal ki sale", today.replace(year=today.year - 1, month=1, day=1),
         today.replace(year=today.year - 1, month=12, day=31)),
        ("2 din pehle ki sale", today - timedelta(days=2), today - timedelta(days=2)),
        ("parson ki sale", today - timedelta(days=2), today - timedelta(days=2)),
        ("pichle 7 din ki sale", today - timedelta(days=6), today),
    ):
        res = await _say(client, owner_headers, text)
        assert res["intent"] == "run_report" and "آج کا" not in res["reply"], (text, res["reply"])
        assert (res["entities"]["start_date"], res["entities"]["end_date"]) == (start.isoformat(), end.isoformat()), text


@pytest.mark.parametrize("text", ["Hamza se 50 kilo cheeni aayi", "50 kilo cheeni aayi 6000 ki"])
@pytest.mark.asyncio
async def test_goods_from_a_supplier_are_a_purchase_not_just_stock(client: AsyncClient, owner_headers, shop, text):
    """Stock was added and the supplier and the Rs. 6000 dropped; recording the delivery later added the stock again."""
    res = await _say(client, owner_headers, text)
    assert _blocked(res) and "Delivery" in res["reply"], (text, res["reply"])
    plain = await _say(client, owner_headers, "50 kilo cheeni stock mein add karo")
    assert plain.get("action_token") and plain["entities"]["items"] == ["Sugar: +50 kg"]


@pytest.mark.asyncio
async def test_paying_off_the_whole_khata(client: AsyncClient, owner_headers, shop):
    """'Ali ne poora hisaab chuka diya' only showed the balance."""
    h = owner_headers
    res = await _say(client, h, "Ali ne poora hisaab chuka diya")
    assert res["intent"] == "record_payment" and res.get("action_token"), res["reply"]
    assert res["entities"]["amount"] == 1200
    assert (await _confirm(client, h, res)).status_code == 200
    assert await _balance(client, h, shop["Ali"]) == pytest.approx(0)


@pytest.mark.asyncio
async def test_goods_on_the_khata_need_their_names(client: AsyncClient, owner_headers, shop):
    """'Ali ko 500 ka saman udhaar diya' answered with Ali's balance as if it were a question."""
    res = await _say(client, owner_headers, "Ali ko 500 ka saman udhaar diya")
    assert res["intent"] == "create_order" and _blocked(res), res["reply"]
    assert "پروڈکٹ" in res["reply"], res["reply"]


@pytest.mark.asyncio
async def test_a_price_label_is_not_the_quantity(client: AsyncClient, owner_headers, shop):
    """'50 wala sabun' (the 50-rupee soap) was read as 50 soaps."""
    res = await _say(client, owner_headers, "50 wala sabun do")
    assert res.get("action_token") and res["entities"]["items"] == ["1 piece Lux Soap"], res["reply"]
    assert res["entities"]["discount"] == 0


@pytest.mark.parametrize("text", ["Bilal aur Ali Helper dono aaye", "Ali aur Noor ne 500 diye",
                                  "Ali aur Noor ko 2 kilo cheeni udhaar"])
@pytest.mark.asyncio
async def test_two_people_in_one_command_are_not_taken_as_one(client: AsyncClient, owner_headers, shop, text):
    """One of the two was marked present, or paid for, and the other dropped."""
    res = await _say(client, owner_headers, text)
    assert _blocked(res), (text, res["reply"])


@pytest.mark.asyncio
async def test_writing_off_part_of_a_khata_is_explained(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "Ali ka 200 maaf kar do")
    assert _blocked(res) and "ne 200 diye" in res["reply"], res["reply"]


@pytest.mark.parametrize("text", ["mujhe chai pila do", "mujhe paani la do"])
@pytest.mark.asyncio
async def test_everyday_requests_are_not_sales(client: AsyncClient, owner_headers, shop, text):
    """A product said with 'do' is a sale only when the classifier is unsure, never in 'mujhe chai pila do'."""
    res = await _say(client, owner_headers, text)
    assert not res.get("action_token"), (text, res["intent"], res["reply"])


@pytest.mark.asyncio
async def test_a_supplier_named_after_a_product_does_not_block_adding_stock(client: AsyncClient, owner_headers, shop):
    r = await client.post("/api/suppliers", json={"name": "Pak Sugar Mills", "phone": "03144440000"}, headers=owner_headers)
    assert r.status_code == 200, r.text
    res = await _say(client, owner_headers, "50 kilo sugar stock mein add karo")
    assert res.get("action_token") and res["entities"]["items"] == ["Sugar: +50 kg"], res["reply"]


@pytest.mark.asyncio
async def test_two_customers_sharing_a_first_name_are_two_people(client: AsyncClient, owner_headers, shop):
    """'Ali aur Ali Raza ne 500 diye' credited Ali Raza and dropped Ali."""
    res = await _say(client, owner_headers, "Ali aur Ali Raza ne 500 diye")
    assert _blocked(res), res["reply"]


@pytest.mark.asyncio
async def test_money_from_a_supplier_said_in_english_is_not_paid_to_them(client: AsyncClient, owner_headers, shop):
    """'Hamza Traders paid 5000' (they paid the shop) was proposed as the shop paying them."""
    res = await _say(client, owner_headers, "Hamza Traders paid 5000")
    assert not res.get("action_token"), (res["intent"], res["reply"])


@pytest.mark.asyncio
async def test_stock_running_short_beside_a_sale(client: AsyncClient, owner_headers, shop):
    """'do kilo' (2 kg) in a stock remark is not 'do' (give); a sale that mentions low stock is still a sale."""
    short = await _say(client, owner_headers, "cheeni do kilo kam hai")
    assert short["intent"] == "check_stock" and not short.get("action_token"), short["reply"]
    sale = await _say(client, owner_headers, "2 kilo cheeni do, stock kam ho raha hai")
    assert sale["intent"] == "create_order" and sale.get("action_token"), sale["reply"]


@pytest.mark.asyncio
async def test_a_product_in_a_customers_name_is_not_a_second_person(client: AsyncClient, owner_headers, shop):
    r = await client.post("/api/customers", json={"name": "Ali Chawal Wala", "phone": "03155550000"}, headers=owner_headers)
    assert r.status_code in (200, 201), r.text
    res = await _say(client, owner_headers, "Ali ko 2 kilo chawal udhaar do")
    assert res.get("action_token") and res["entities"]["customer"] == "Ali", res["reply"]


# Round 4: money said for an earlier day, someone's phone number, "chai pani", a report for a date,
# the Pakistan day (it starts at 19:00 UTC the day before), and two Confirm taps that race.

def _pk_today():
    return datetime.now(timezone(timedelta(hours=5))).date()


def _pk_day(stamp: str) -> str:
    """The Pakistan date of a saved timestamp (a bare date stays as it is)."""
    if len(stamp) == 10:
        return stamp
    return datetime.fromisoformat(stamp).astimezone(timezone(timedelta(hours=5))).date().isoformat()


def _earlier_date_of_month():
    """A day number said as 'N tarikh' that is not today, and the date it means (the latest one before today)."""
    today = _pk_today()
    if today.day > 1:
        return 1, today.replace(day=1).isoformat()
    return 28, (today - timedelta(days=1)).replace(day=28).isoformat()


@pytest.mark.asyncio
@pytest.mark.parametrize("text,days", [("Ali ne kal 500 diye", 1), ("Ali ne parson 500 diye the", 2),
                                       ("Ali ne 3 din pehle 500 diye", 3), ("علی نے کل 500 دیے", 1)])
async def test_a_payment_said_for_an_earlier_day_is_saved_on_that_day(client: AsyncClient, owner_headers, shop,
                                                                      text, days):
    """'Ali ne kal 500 diye' was saved as today's payment, and the confirm message named no day."""
    day = (_pk_today() - timedelta(days=days)).isoformat()
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "record_payment" and res.get("action_token"), res["reply"]
    assert res["entities"].get("date") == day and day in res["confirm_message"], res["confirm_message"]
    assert (await _confirm(client, owner_headers, res)).status_code == 200
    hist = (await client.get(f"/api/customers/{shop['Ali']}/history", headers=owner_headers)).json()
    paid = [e for e in hist if e["type"] == "payment_received"]
    assert len(paid) == 1 and _pk_day(paid[0]["date"]) == day, paid


@pytest.mark.asyncio
async def test_a_payment_said_for_a_date_of_the_month(client: AsyncClient, owner_headers, shop):
    n, day = _earlier_date_of_month()
    res = await _say(client, owner_headers, f"Ali ne {n} tarikh ko 500 diye")
    assert res["intent"] == "record_payment" and res["entities"]["amount"] == 500, res["reply"]
    assert res["entities"].get("date") == day and day in res["confirm_message"], res["confirm_message"]


@pytest.mark.asyncio
async def test_an_expense_said_for_an_earlier_day_is_saved_on_that_day(client: AsyncClient, owner_headers, shop):
    day, today = (_pk_today() - timedelta(days=1)).isoformat(), _pk_today().isoformat()
    res = await _say(client, owner_headers, "kal bijli ka bill 2000 diya")
    assert res["intent"] == "add_expense" and res["entities"].get("date") == day, res["reply"]
    assert day in res["confirm_message"], res["confirm_message"]
    assert (await _confirm(client, owner_headers, res)).status_code == 200
    then = (await client.get(f"/api/reports/summary?start_date={day}&end_date={day}", headers=owner_headers)).json()
    now = (await client.get(f"/api/reports/summary?start_date={today}&end_date={today}", headers=owner_headers)).json()
    assert then["total_expenses"] == 2000 and now["total_expenses"] == 0, (then, now)


@pytest.mark.asyncio
@pytest.mark.parametrize("text,intent", [
    ("kal Ali ko 2 kilo cheeni udhaar di thi", "create_order"),
    ("kal Hamza Traders ko 5000 diye", "supplier_payment"),
    ("kal 50 kilo cheeni stock mein add ki thi", "add_stock"),
    ("pichle hafte Ali ne 500 diye", "record_payment"),  # a span of days: no single day to save it on
])
async def test_an_entry_for_an_earlier_day_that_goes_in_today_says_so(client: AsyncClient, owner_headers, shop,
                                                                      text, intent):
    """These were saved with today's date without a word about it."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == intent and res.get("action_token"), res["reply"]
    assert "آج کی تاریخ" in res["confirm_message"] and "today's date" in res["confirm_message"], res["confirm_message"]


@pytest.mark.asyncio
async def test_a_report_for_a_date_of_the_month(client: AsyncClient, owner_headers, shop):
    """'5 tarikh ki sale kitni thi' answered with today's figures."""
    n, day = _earlier_date_of_month()
    res = await _say(client, owner_headers, f"{n} tarikh ki sale kitni thi")
    assert res["intent"] == "run_report" and res["entities"].get("start_date") == day, res["reply"]
    assert res["entities"]["end_date"] == day


@pytest.mark.asyncio
@pytest.mark.parametrize("text,who,phone", [("Ali ka number kya hai", "Ali", "03001231500"),
                                            ("Hamza Traders ka number kya hai", "Hamza Traders", "03111110000")])
async def test_asking_for_someones_number(client: AsyncClient, owner_headers, shop, text, who, phone):
    """'Ali ka number kya hai' went unknown ('... kya he' worked); a supplier's number was not looked up."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "call_customer" and res["entities"].get("person") == who, res["reply"]
    assert res["entities"]["phone"] == phone and not res.get("action_token")


@pytest.mark.asyncio
@pytest.mark.parametrize("text,category", [("chai pani 300", "operations"), ("chai paani 200 cash", "operations"),
                                           ("pani ka bill 900", "utilities"), ("paani ka bill 900", "utilities")])
async def test_chai_pani_is_tea_not_the_water_bill(client: AsyncClient, owner_headers, shop, text, category):
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "add_expense" and res["entities"]["category"] == category, res["reply"]


@pytest.mark.asyncio
async def test_a_pakistan_day_starts_at_7pm_utc_the_day_before(client: AsyncClient, owner_headers, shop, monkeypatch):
    """A sale at 1:30 am in Pakistan belongs to that day, though its UTC date is the day before: reports and the
    dashboard used the UTC date, so between midnight and 5 am they showed the wrong day's figures."""
    from app.database import get_database, reset_current_shop, set_current_shop
    from app.services import cashbook_service
    from tests.conftest import shop_of
    h = owner_headers
    late = await client.post("/api/orders", json={"line_items": [{"product_id": shop["Atta"], "quantity": 1}],
                                                  "payment_method": "cash", "amount_paid_now": 120}, headers=h)
    evening = await client.post("/api/orders", json={"line_items": [{"product_id": shop["Atta"], "quantity": 2}],
                                                     "payment_method": "cash", "amount_paid_now": 240}, headers=h)
    assert late.status_code == 200 and evening.status_code == 200, (late.text, evening.text)
    paid = await client.post("/api/customers/payments", json={"customer_id": shop["Ali"], "amount": 300,
                                                              "date": "2026-11-09T21:00:00+00:00"}, headers=h)
    assert paid.status_code == 200, paid.text
    tok = set_current_shop(shop_of(h))
    db = get_database()
    await db["orders"].update_one({"_id": late.json()["id"]}, {"$set": {"created_at": "2026-11-09T20:30:00+00:00"}})
    await db["orders"].update_one({"_id": evening.json()["id"]}, {"$set": {"created_at": "2026-11-09T18:00:00+00:00"}})
    reset_current_shop(tok)
    tenth = (await client.get("/api/reports/summary?start_date=2026-11-10&end_date=2026-11-10", headers=h)).json()
    ninth = (await client.get("/api/reports/summary?start_date=2026-11-09&end_date=2026-11-09", headers=h)).json()
    assert tenth["total_revenue"] == 120 and ninth["total_revenue"] == 240, (tenth, ninth)
    monkeypatch.setattr(cashbook_service, "_today_local", lambda: "2026-11-10")
    dash = (await client.get("/api/reports/dashboard", headers=h)).json()
    assert dash["today_revenue"] == 120 and dash["order_count"] == 1 and dash["cash_collected"] == 420, dash
    res = await _say(client, h, "aaj ki report")
    assert res["intent"] == "run_report" and res["entities"]["today_revenue"] == 120, res["reply"]


@pytest.mark.asyncio
async def test_two_confirm_taps_that_race_save_the_entry_once(client: AsyncClient, owner_headers, shop, monkeypatch):
    """When both taps pass the 'already done' check before either is saved, the second must get 409, not 500
    (MongoDB refuses the second mark with a duplicate key) and the payment must be saved once."""
    import app.routers.ai as ai_router
    real = ai_router.get_database

    class _Unsaved:  # voice_actions as the second tap sees it: the first tap's mark is not there yet
        def __init__(self, coll):
            self._coll = coll

        def __getattr__(self, name):
            return getattr(self._coll, name)

        async def find_one(self, *args, **kwargs):
            return None

    class _Racing:
        def __init__(self, db):
            self._db = db

        def __getitem__(self, name):
            return _Unsaved(self._db[name]) if name == "voice_actions" else self._db[name]

    monkeypatch.setattr(ai_router, "get_database", lambda: _Racing(real()))
    res = await _say(client, owner_headers, "Ali ne 500 diye")
    first = await _confirm(client, owner_headers, res)
    second = await _confirm(client, owner_headers, res)
    assert first.status_code == 200 and second.status_code == 409, (first.status_code, second.status_code, second.text)
    ali = (await client.get(f"/api/customers/{shop['Ali']}", headers=owner_headers)).json()
    assert ali["balance_due"] == 700, ali


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["Ali ne 500 diye, baqi kal dega", "Ali ne 500 diye baqi parson dega",
                                  "Ali ne kal wala udhaar 500 diya", "Ali ne kal tak ka udhaar 500 diya"])
async def test_a_day_for_later_or_for_what_the_money_was_is_not_its_date(client: AsyncClient, owner_headers, shop, text):
    """'baqi kal dega' is when the rest will come, 'kal wala udhaar' what the money is for: the payment is today's."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "record_payment" and res.get("action_token"), res["reply"]
    assert "date" not in res["entities"] and "today's date" not in res["confirm_message"], res["confirm_message"]


@pytest.mark.asyncio
async def test_the_day_of_a_payment_beside_a_promise_for_the_rest(client: AsyncClient, owner_headers, shop):
    day = (_pk_today() - timedelta(days=1)).isoformat()
    res = await _say(client, owner_headers, "Ali ne kal 500 diye, baqi parson dega")
    assert res["intent"] == "record_payment" and res["entities"].get("date") == day, res["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["Ali kal paise dega, abhi 2 kilo cheeni de do", "Ali ko 2 kilo cheeni do, paise kal dega"])
async def test_a_promise_to_pay_later_is_not_a_sale_on_another_day(client: AsyncClient, owner_headers, shop, text):
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "create_order" and res.get("action_token"), res["reply"]
    assert "today's date" not in res["confirm_message"], res["confirm_message"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["2 anday toot gaye", "2 ande toot gaye", "انڈے 2 ٹوٹ گئے", "2 eggs broke",
                                  "ek tel ki bottle gir ke toot gayi", "kal 2 anday toot gaye the"])
async def test_broken_goods_are_not_a_sale(client: AsyncClient, owner_headers, shop, text):
    """'2 anday toot gaye' (2 eggs broke) was proposed as a cash sale to a walk-in customer."""
    res = await _say(client, owner_headers, text)
    assert not res.get("action_token") and "Adjust Stock" in res["reply"], (res["intent"], res["reply"])


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["2 kilo cheeni wapas aayi", "ek sabun wapas aaya"])
async def test_goods_coming_back_are_a_return_not_new_stock(client: AsyncClient, owner_headers, shop, text):
    """With a retrained model (Dec 2026) '2 kilo cheeni wapas aayi' was offered as +2 kg of stock: returns
    are recorded from the order screen, never added by voice."""
    res = await _say(client, owner_headers, text)
    assert not res.get("action_token") and "Return" in res["reply"], (res["intent"], res["reply"])


@pytest.mark.asyncio
async def test_a_sale_that_mentions_broken_goods_is_still_a_sale(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "2 ande do, purane toot gaye the")
    assert res["intent"] == "create_order" and res.get("action_token"), res["reply"]


@pytest.mark.asyncio
async def test_a_payment_of_the_whole_credit_with_its_amount(client: AsyncClient, owner_headers, shop):
    """'Ali ne kal tak ka sara udhaar 1200 de diya' showed Ali's balance instead of recording the 1200."""
    res = await _say(client, owner_headers, "Ali ne kal tak ka sara udhaar 1200 de diya")
    assert res["intent"] == "record_payment" and res["entities"]["amount"] == 1200, res["reply"]
    assert res.get("action_token") and "date" not in res["entities"], res["reply"]


@pytest.mark.asyncio
async def test_a_new_number_said_for_a_customer_is_offered_as_a_change_not_dialled(client: AsyncClient, owner_headers,
                                                                                   shop):
    """'Ali ka number 03009998887 hai' offered to call Ali's saved 03001231500. Since 8 Dec 2026 voice offers to
    change the number, after a yes."""
    res = await _say(client, owner_headers, "Ali ka number 03009998887 hai")
    assert res["intent"] == "update_customer" and res.get("action_token") and not res.get("phone_url"), res
    assert "03001231500" in res["confirm_message"] and "03009998887" in res["confirm_message"], res["confirm_message"]
    same = await _say(client, owner_headers, "03001231500 ko call karo")
    assert same["intent"] == "call_customer" and same.get("phone_url"), same["reply"]


@pytest.mark.asyncio
async def test_too_little_money_for_one_piece_is_explained(client: AsyncClient, owner_headers, shop):
    """'100 ka sabun do' (soap is Rs. 120 a piece) got 'say that again'; the price is now explained."""
    res = await _say(client, owner_headers, "100 ka sabun do")
    assert res["intent"] == "create_order" and not res.get("action_token"), res["reply"]
    assert "120" in res["reply"] and "whole piece" in res["reply"], res["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["Surf ka stock batao", "sabun ka stock dikhao", "Pepsi ka stock kitna hai"])
async def test_a_products_stock_asked_when_the_model_is_unsure(client: AsyncClient, owner_headers, shop, text):
    """'Surf ka stock batao' got 'say that again' (the model leaned to adding stock but was unsure)."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "check_stock" and not res.get("action_token"), res["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text,qty", [("pauna kilo chawal do", 0.75), ("پونا کلو چاول دو", 0.75),
                                      ("paune do kilo cheeni do", 1.75), ("sawa kilo cheeni do", 1.25)])
async def test_three_quarters_said_as_a_word(client: AsyncClient, owner_headers, shop, text, qty):
    """'pauna kilo chawal do' (3/4 kg) was proposed as 1 kg."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "create_order" and res.get("action_token"), res["reply"]
    assert res["entities"]["items"][0].startswith(f"{qty:g} kg"), res["entities"]


# Round 5 (7 Dec 2026, found on the phone): English phrasings. "tell me alis remaining balance" was answered with
# every customer's total, "Ali Razas balance" with Ali's, and a question about all customers was offered as a new one.
@pytest.mark.asyncio
@pytest.mark.parametrize("text,who,balance", [
    ("tell me alis remaining balance", "Ali", 1200), ("alis balance", "Ali", 1200),
    ("what is noors balance", "Noor Bibi", 400), ("Ali Razas balance", "Ali Raza", 800),
    ("show alis khata", "Ali", 1200), ("what does ali owe", "Ali", 1200),
])
async def test_a_name_said_with_an_english_s_gives_that_customers_balance(client: AsyncClient, owner_headers, shop,
                                                                          text, who, balance):
    """'alis' (Ali's, typed without the apostrophe) did not match Ali: the reply was every customer's total,
    or 'say that again'. 'Ali Razas balance' gave Ali's balance, and 'what does ali owe' was a price check."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "check_balance", res
    assert res["entities"].get("person") == who and res["entities"].get("balance") == balance, res


@pytest.mark.asyncio
async def test_a_name_that_ends_in_s_stays_that_name(client: AsyncClient, owner_headers, shop):
    """Guard for the rule above: with customers Hari and Haris, 'haris balance' is Haris, never Hari."""
    for name, phone, balance in (("Hari", "03401110001", 300), ("Haris", "03401110002", 700)):
        r = await client.post("/api/customers", json={"name": name, "phone": phone, "opening_balance": balance},
                              headers=owner_headers)
        assert r.status_code in (200, 201), r.text
    for text in ("haris balance", "haris ka balance"):
        res = await _say(client, owner_headers, text)
        assert res["entities"].get("person") == "Haris", res


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["what is alis number", "give me alis phone number"])
async def test_a_number_asked_with_an_english_s(client: AsyncClient, owner_headers, shop, text):
    """'what is alis number' got 'say that again'."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "call_customer" and res["entities"].get("person") == "Ali", res


@pytest.mark.asyncio
async def test_a_payment_said_with_an_english_s_finds_the_customer(client: AsyncClient, owner_headers, shop):
    """'alis payment of 500 received' answered 'No customer called Customer'."""
    res = await _say(client, owner_headers, "alis payment of 500 received")
    assert res["intent"] == "record_payment", res
    assert res["entities"].get("person") == "Ali" and res["entities"]["amount"] == 500, res


@pytest.mark.asyncio
@pytest.mark.parametrize("text,who,amount", [("noor paid 200 today", "Noor Bibi", 200),
                                             ("ali raza paid 300 today", "Ali Raza", 300)])
async def test_a_customer_who_paid_is_never_an_expense(client: AsyncClient, owner_headers, shop, text, who, amount):
    """'noor paid 200 today' was offered as a shop expense of Rs. 200."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "record_payment", res
    assert res["entities"].get("person") == who and res["entities"]["amount"] == amount, res


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["total balance of all customers", "how much do all customers owe",
                                  "sab customers ka total balance", "what is the total udhaar",
                                  "market mein kitna udhaar hai", "total balance batao"])
async def test_all_customers_balance_is_the_total_never_a_new_customer(client: AsyncClient, owner_headers, shop, text):
    """'total balance of all customers' was offered as a new customer called 'total balance of all customers';
    'what is the total udhaar' got 'say that again'. The total now also says in English that it is everyone's."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "check_balance" and not res.get("action_token"), res
    assert res["entities"].get("total_pending") == 1200 + 800 + 400 + 2500, res
    assert "All customers" in res["reply"], res["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["what is sajid's balance", "what is sajid’s balance", "balance of sajid"])
async def test_an_unknown_name_in_an_english_question_is_not_answered_with_the_total(client: AsyncClient,
                                                                                     owner_headers, shop, text):
    """'what is sajid's balance' (no such customer) was answered with every customer's total."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "check_balance", res
    assert res["entities"].get("customer_found") is False and "total_pending" not in res["entities"], res
    assert "sajid" in res["reply"].lower(), res["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["paid ali 500", "paid 500 to ali", "gave 500 to ali raza"])
async def test_money_paid_to_a_customer_in_english_is_not_money_received(client: AsyncClient, owner_headers, shop, text):
    """'paid ali 500' (the shop paid Ali) was proposed as Ali paying the shop Rs. 500."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "record_payment" and not res.get("action_token"), res
    assert "not money received" in res["reply"], res["reply"]


@pytest.mark.asyncio
async def test_money_paid_by_a_customer_in_english_is_still_money_received(client: AsyncClient, owner_headers, shop):
    """Guard for the rule above: '500 paid by ali' is Ali paying the shop."""
    res = await _say(client, owner_headers, "500 paid by ali")
    assert res["intent"] == "record_payment" and res.get("action_token"), res
    assert res["entities"]["person"] == "Ali" and res["entities"]["amount"] == 500, res


@pytest.mark.asyncio
async def test_an_amount_paid_is_never_attendance(client: AsyncClient, owner_headers, shop):
    """'bilal paid 200 today' marked the employee Bilal Cashier present."""
    res = await _say(client, owner_headers, "bilal paid 200 today")
    assert res["intent"] != "mark_attendance", res


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["how much do i owe", "mujhe kitna dena hai", "sab suppliers ka balance",
                                  "humne suppliers ko kitna dena hai"])
async def test_what_the_shop_owes_its_suppliers(client: AsyncClient, owner_headers, shop, text):
    """'how much do i owe' was answered with what the customers owe the shop; 'mujhe kitna dena hai' and
    'sab suppliers ka balance' got 'say that again'."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "check_balance" and not res.get("action_token"), res
    assert res["entities"].get("total_owed_to_suppliers") == 20000 + 5000, res
    assert "Hamza Traders" in res["reply"] and "suppliers" in res["reply"], res["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["who owes me money", "sab ka balance batao", "kis ka udhaar sab se zyada hai"])
async def test_everyones_balance_names_who_owes_the_most(client: AsyncClient, owner_headers, shop, text):
    """'who owes me money' got the help list; the total now names the customers who owe the most."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "check_balance", res
    assert res["entities"].get("total_pending") == 4900, res
    assert "Haji Rafiq" in res["reply"] and "Most:" in res["reply"], res["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["how much salary is remaining for bilal", "what is bilal's salary",
                                  "has bilal's salary been paid"])
async def test_a_salary_question_in_english_pays_nothing(client: AsyncClient, owner_headers, shop, text):
    """'how much salary is remaining for bilal' was proposed as paying Bilal's Rs. 25000 salary."""
    await _finalized_payroll(client, owner_headers, shop)
    res = await _say(client, owner_headers, text)
    assert not res.get("action_token") and "25000" in res["reply"], res["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["did ali pay 500", "how many eggs are in stock", "what if noor pays 300"])
async def test_an_english_question_records_nothing(client: AsyncClient, owner_headers, shop, text):
    """A question asked in English was not seen as one, so it could be proposed as a payment or a stock change."""
    res = await _say(client, owner_headers, text)
    assert not res.get("action_token"), res


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["do kilo cheeni do", "do sabun do"])
async def test_roman_urdu_do_at_the_start_is_still_a_sale(client: AsyncClient, owner_headers, shop, text):
    """Guard for the rule above: 'do' (two / give) is Roman Urdu, not the English question word."""
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "create_order" and res.get("action_token"), res
