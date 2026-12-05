"""Voice commands that gave wrong results when tested on purpose (Dec 2026).

Each case here failed before the fix: a wrong amount, customer, direction, quantity
or unit, or a saved record that differed from what the user confirmed.
"""
import urllib.parse

import pytest  # type: ignore
import pytest_asyncio  # type: ignore
from httpx import AsyncClient  # type: ignore

from app.services.ai_service import _extract_amount, _extract_quantity_from_segment

PRODUCTS = [  # name, Urdu name, unit, price, stock
    ("Sugar", "چینی", "kg", 150, 100), ("Basmati Rice", "چاول", "kg", 300, 80),
    ("Tapal Danedar", "پتی", "kg", 1200, 10), ("Lipton Yellow Label", "لپٹن چائے", "kg", 1400, 10),
    ("Masoor Daal", "دال مسور", "kg", 320, 30), ("Chana Daal", "دال چنا", "kg", 280, 30),
    ("Cooking Oil", "تیل", "litre", 550, 50), ("Lux Soap", "صابن", "piece", 120, 60),
    ("Eggs", "انڈے", "piece", 25, 300), ("Atta", "آٹا", "kg", 120, 200),
]
CUSTOMERS = [  # name, phone, opening balance
    ("Ali", "03001231500", 1200), ("Ali Raza", "03211234567", 800), ("Khalid Mehmood", "03335552000", 0),
    ("Muhammad Aslam", "03007654321", 0), ("Muhammad Asif", "03117654322", 0), ("Imran Khan", "03019998887", 0),
    ("Sajjad Khan", "03024445556", 0), ("علی حسن", "03030001112", 650), ("Bilal Ahmed", "03051112223", 0),
    ("Zubair Wali", "03040001113", 0),
]
EMPLOYEES = ["Bilal Cashier", "Ali Helper", "Imam Din"]  # Imam Din has left (inactive)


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
    return ids


async def _say(client, h, text, context=None):
    body = {"text": text} if context is None else {"text": text, "context": context}
    r = await client.post("/api/ai/intent", json=body, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _confirm(client, h, res):
    return await client.post("/api/ai/confirm", json={"action_token": res["action_token"]}, headers=h)


async def _balance(client, h, customer_id):
    return (await client.get(f"/api/customers/{customer_id}", headers=h)).json()["balance_due"]


# ── Numbers ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text,expected", [
    ("Ali ne 2 hazar 5 sau rupay diye", 2500), ("Ali ne 2 ہزار 5 سو دیے", 2500),
    ("Ali ne bara sau rupay diye", 1200), ("Ali ne sola sau diye", 1600), ("Ali ne panch sau diye", 500),
    ("علی نے بائیس سو روپے دیے", 2200), ("Ali ne 1,50,000 rupay diye", 150000), ("Ali ne 5 crore diye", 50_000_000),
    ("Ali ne five hundred rupees diye", 500), ("Ali ne pachattar rupay diye", 75),
    ("Ali ne saarhe teen hazar diye", 3500), ("Ali ne pone do sau diye", 175),
    # the money paid, not the balance left over or simply the biggest number
    ("Ali ne 500 diye ab 1500 baqi hain", 500), ("Ali ke 2000 baqi thay us ne 500 diye", 500),
    ("Ali ne 500 mein se 300 diye", 300), ("Aslam ne 3 din pehle 700 diye", 700),
    ("03001231500 wale ne 500 diye", 500),  # a phone number is never an amount
])
def test_amount_is_the_money_actually_spoken(text, expected):
    assert _extract_amount(text) == expected


@pytest.mark.asyncio
async def test_spoken_amount_reaches_the_payment(client: AsyncClient, owner_headers, shop):
    """The old pre-pass turned '2 hazar 5 sau' into '2000 500' and then read 500."""
    for text, amount in (("Ali ne 2 hazar 5 sau rupay diye", 2500), ("Ali ne 2 ہزار 5 سو دیے", 2500),
                         ("Ali ne 5 س دیے", 500)):
        res = await _say(client, owner_headers, text)
        assert (res["intent"], res["entities"].get("amount")) == ("record_payment", amount), text


@pytest.mark.parametrize("text,expected", [
    ("do paao cheeni", 0.5), ("saarhe teen kilo atta", 3.5), ("sawa kilo cheeni", 1.25), ("pone do kilo cheeni", 1.75),
    ("panch kilo atta", 5.0), ("250 gram cheeni", 0.25), ("100 گرام پتی", 0.1), ("500 ml tel", 0.5),
    ("1 درجن انڈے", 12.0),
    # Rs.-worth phrases and "saath" (with) are not quantities
    ("paanch sau ki cheeni", 1.0), ("چار سو کی چینی", 1.0), ("sau ki cheeni", 1.0), ("cheeni saath mein chawal", 1.0),
])
def test_quantity_reads_fractions_and_units(text, expected):
    assert _extract_quantity_from_segment(text) == pytest.approx(expected)


# ── Sales ──────────────────────────────────────────────────────────────────────
SALES = [  # what is said, lines shown (and saved), total
    ("250 gram cheeni becho", ["0.25 kg Sugar"], 37.5),
    ("100 گرام پتی دے دو", ["0.1 kg Tapal Danedar"], 120),
    ("500 ml tel becho", ["0.5 litre Cooking Oil"], 275),
    ("1 درجن انڈے دو", ["12 piece Eggs"], 300),
    ("do paao cheeni becho", ["0.5 kg Sugar"], 75),
    ("saarhe teen kilo atta becho", ["3.5 kg Atta"], 420),
    ("sawa kilo cheeni becho", ["1.25 kg Sugar"], 187.5),
    ("panch kilo atta do", ["5 kg Atta"], 600),
    ("paanch sau ki cheeni becho", ["3.34 kg Sugar"], 500),
    ("چار سو کی چینی دے دو", ["2.67 kg Sugar"], 400),
    ("1,500 ki cheeni do", ["10 kg Sugar"], 1500),
    ("2 kilo cheeni ke saath 1 kilo chawal do", ["2 kg Sugar", "1 kg Basmati Rice"], 600),
    ("Ali ko cheeni saath mein chawal bhi do", ["1 kg Sugar", "1 kg Basmati Rice"], 450),
    ("2 kilo cheeni aur 3 kilo cheeni do", ["5 kg Sugar"], 750),
    ("Lipton chai aadha kilo do", ["0.5 kg Lipton Yellow Label"], 700),
    ("chana daal 2 kilo do", ["2 kg Chana Daal"], 560),
    ("5 kilo cheeni 50 discount becho", ["5 kg Sugar"], 700),
    ("2 kilo cheeni 250 rupay mein becho", ["2 kg Sugar"], 250),  # a lower price is a discount
    ("2 kilo cheeni 500 rupay mein becho", ["2 kg Sugar"], 300),  # never more than the list price
    ("cheeni ki bori becho 6500 ki", ["50 kg Sugar"], 6500),  # "N ki" after a unit quantity is the price
    ("2 kilo cheeni 250 ki do", ["2 kg Sugar"], 250),
]


@pytest.mark.asyncio
async def test_sale_lines_and_total_match_what_was_said(client: AsyncClient, owner_headers, shop):
    wrong = {}
    for text, items, total in SALES:
        res = await _say(client, owner_headers, text)
        got = (res["intent"], res["entities"].get("items"), res["entities"].get("estimated_total"),
               bool(res.get("action_token")))
        if got != ("create_order", items, pytest.approx(total), True):
            wrong[text] = got
    assert not wrong, wrong


@pytest.mark.asyncio
async def test_sale_is_not_offered_when_it_cannot_be_saved(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    credit = await _say(client, h, "2 kilo cheeni udhaar becho")  # credit needs a customer
    assert not credit.get("action_token") and credit.get("follow_up_prompt") == "ASK_NAME"
    for text in ("Ali ko 2 kilo cheeni do, 500 kam kar do",  # discount bigger than the bill
                 "Ali ko 500 kilo cheeni do",                 # more than the stock
                 "Lipton chai 1 packet do"):                  # stocked in kg, not packets
        res = await _say(client, h, text)
        assert res["intent"] == "create_order" and not res.get("action_token"), (text, res["reply"])
    which = await _say(client, h, "daal 2 kilo do")  # two kinds of daal: ask which
    assert not which.get("action_token")
    assert "Masoor Daal" in which["reply"] and "Chana Daal" in which["reply"]
    arrived = await _say(client, h, "cheeni ki bori aayi 6500 ki")  # stock arriving, not a sale
    assert not (arrived["intent"] == "create_order" and arrived.get("action_token")), arrived["reply"]


@pytest.mark.asyncio
async def test_sale_to_a_name_that_is_not_a_customer(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    credit = await _say(client, h, "Tariq ko 2 kilo cheeni udhaar do")  # no customer called Tariq
    assert not credit.get("action_token") and credit.get("follow_up_prompt") == "ASK_NAME"
    assert "Tariq" in credit["reply"], credit["reply"]
    cash = await _say(client, h, "Tariq ko 5 kilo cheeni aur 1 litre tel becho")
    assert cash.get("action_token") and cash["entities"]["customer"] == "Walk-in Customer"
    assert "Tariq" in cash["confirm_message"], cash["confirm_message"]  # says it will be a walk-in sale
    known = await _say(client, h, "Ali ko 2 kilo cheeni do")
    assert "walk-in" not in known["confirm_message"].lower(), known["confirm_message"]
    no_items = await _say(client, h, "Ali ka 500 udhaar likho")  # Ali exists: never "'Ali' not found"
    assert not no_items.get("action_token") and "'Ali'" not in no_items["reply"], no_items["reply"]


# ── People ─────────────────────────────────────────────────────────────────────
PAYMENTS = [  # what is said, customer the payment is for (None: nothing offered)
    ("Ali ne 1500 rupay diye", "Ali"),
    ("Ali Raza ne 2000 diye", "Ali Raza"),           # Khalid's phone ends in 2000
    ("Khalid ne 300 diye", "Khalid Mehmood"),        # "khalid" contains "ali"
    ("علی نے 500 روپے دیے", "Ali"),
    ("03001231500 wale ne 500 diye", "Ali"),         # Ali's full phone number
    ("Zahid ne 1500 diye", None),                    # no Zahid (Ali's phone ends in 1500)
    ("Wali ne 300 diye", None),
    ("Muhammad ne 400 diye", None),                  # two Muhammads
    ("Khan sahab ne 500 diye", None),                # two Khans
    ("محمد نے 500 روپے دیے", None),
]


@pytest.mark.asyncio
async def test_payment_goes_to_the_customer_named_or_asks(client: AsyncClient, owner_headers, shop):
    wrong = {}
    for text, person in PAYMENTS:
        res = await _say(client, owner_headers, text)
        got = res["entities"].get("person") if res.get("action_token") else None
        if got != person:
            wrong[text] = (res["intent"], got, res["reply"][:80])
    assert not wrong, wrong
    ask = await _say(client, owner_headers, "Muhammad ne 400 diye")
    assert ask.get("follow_up_prompt") == "ASK_NAME"
    assert "Muhammad Aslam" in ask["reply"] and "Muhammad Asif" in ask["reply"]


@pytest.mark.asyncio
async def test_balance_lookup_by_name(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    for text, person in (("Zubair ka khata batao", "Zubair Wali"), ("Imran Khan ka khata batao", "Imran Khan")):
        res = await _say(client, h, text)
        assert (res["intent"], res["entities"].get("person")) == ("check_balance", person), (text, res["reply"])
    unknown = await _say(client, h, "Sajid ka balance batao")  # not a customer: not everyone's total either
    assert unknown["intent"] == "check_balance" and "total_pending" not in unknown["entities"]
    assert "Sajid" in unknown["reply"]
    everyone = await _say(client, h, "sab ka baqaya batao")
    assert everyone["entities"]["total_pending"] == 1200 + 800 + 650


@pytest.mark.parametrize("text", [
    "Ali ko 500 rupay diye",          # the shop paid Ali
    "Ali ne 500 nahi diye",           # he did not pay
    "kya Ali ne 500 diye",            # a question
    "Ali kal 500 dega",               # a promise
    "Ali ko 500 wapas kiye",          # a refund
    "Ali ne 2 kilo cheeni wapas ki",  # goods returned
])
@pytest.mark.asyncio
async def test_not_a_payment_received(client: AsyncClient, owner_headers, shop, text):
    res = await _say(client, owner_headers, text)
    assert not (res.get("action_token") and res["intent"] in ("record_payment", "create_order")), res["reply"]


@pytest.mark.asyncio
async def test_plain_payment_still_offered(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "Ali ne 500 diye")
    assert res["intent"] == "record_payment" and res.get("action_token")
    assert (res["entities"]["person"], res["entities"]["amount"]) == ("Ali", 500)


# ── Attendance ─────────────────────────────────────────────────────────────────
ATTENDANCE = [  # what is said, employee, status
    ("Bilal aaj nahi aaya", "Bilal Cashier", "absent"),
    ("بلال آج نہیں آیا", "Bilal Cashier", "absent"),
    ("Bilal chutti pe hai", "Bilal Cashier", "leave"),
    ("Bilal leave pe hai", "Bilal Cashier", "leave"),
    ("Bilal ki aadhi din ki hazri", "Bilal Cashier", "half_day"),
    ("Bilal absent nahi hai", "Bilal Cashier", "present"),
    ("Ali Helper ki hazri lagao", "Ali Helper", "present"),
    ("Bilal ki hazri lagao", "Bilal Cashier", "present"),
]


@pytest.mark.asyncio
async def test_attendance_status_and_employee(client: AsyncClient, owner_headers, shop):
    from app.services.employee_service import _today_local
    wrong = {}
    for text, person, status in ATTENDANCE:
        res = await _say(client, owner_headers, text)
        e = res["entities"]
        got = (res["intent"], e.get("person"), e.get("status"), e.get("date"), bool(res.get("action_token")))
        if got != ("mark_attendance", person, status, _today_local(), True):
            wrong[text] = got
    assert not wrong, wrong
    left = await _say(client, owner_headers, "Imam Din ki hazri lagao")  # inactive employee
    assert not left.get("action_token")


# ── Money out ──────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_money_out_guards(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    assert not (await _say(client, h, "Imam Din ko 15000 tankhwah do")).get("action_token")  # inactive
    assert not (await _say(client, h, "bijli ka bill 99999999 rupay")).get("action_token")   # beyond any real bill
    short = await _say(client, h, "chai ka kharcha 200")  # empty cash wallet: warn first, like the manual screen
    assert short.get("action_token") and "⚠️" in short["confirm_message"]
    assert (await _confirm(client, h, short)).status_code == 200


# ── Salary goes through payroll ───────────────────────────────────────────────
# SRS Table 4.16: pay_salary takes the employee, month and wallet (no amount). UC-07 / FR-07: the owner
# finalizes the month, then marks each salary paid from a wallet. SDD markPaid: only a finalized record.
SAL_MONTH = "2026-06"  # 30 days, already over


async def _finalized_payroll(client, h, shop, month=SAL_MONTH):
    for name in ("Bilal Cashier", "Ali Helper"):
        for d in range(1, 31):
            r = await client.post("/api/attendance", json={"employee_id": shop[name], "date": f"{month}-{d:02d}",
                                                           "status": "present"}, headers=h)
            assert r.status_code == 200, r.text
    run = (await client.post("/api/payroll/generate", json={"month": month}, headers=h)).json()
    fin = await client.post(f"/api/payroll/{run['id']}/finalize", headers=h)
    assert fin.status_code == 200, fin.text
    return run["id"]


async def _salary_expenses(client, h):
    return [e for e in (await client.get("/api/cashbook/expenses", headers=h)).json() if e["category"] == "salary"]


@pytest.mark.asyncio
async def test_salary_said_before_the_month_is_finalized_is_not_paid(client: AsyncClient, owner_headers, shop):
    """Found on the phone: 'Bilal ko 15000 tankhwah di' mid-month, then Payroll paid the whole month again."""
    h = owner_headers
    for text in ("Bilal ko 15000 tankhwah di", "Bilal ki tankhwah cash se de do", "Bilal ki is mahine ki tankhwah do"):
        res = await _say(client, h, text)
        assert res["intent"] == "pay_salary" and not res.get("action_token"), (text, res["reply"])
        assert "Payroll" in res["reply"] and res["ok"] is False, (text, res["reply"])
    assert await _salary_expenses(client, h) == []


@pytest.mark.asyncio
async def test_voice_salary_pays_the_payroll_salary_once(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    run_id = await _finalized_payroll(client, h, shop)
    wrong = await _say(client, h, "Bilal ko 15000 tankhwah di")  # payroll says 25,000: no part or advance salary
    assert not wrong.get("action_token") and "25000" in wrong["reply"], wrong["reply"]

    res = await _say(client, h, "Bilal ki tankhwah jazzcash se de do")  # no month said: the finalized one waiting
    assert res.get("action_token"), res["reply"]
    assert "25000" in res["confirm_message"] and res["entities"]["month"] == SAL_MONTH
    assert res["entities"]["amount"] == 25000 and res["entities"]["payment_method"] == "jazzcash"
    assert (await _confirm(client, h, res)).status_code == 200

    for text in ("Bilal ki tankhwah de do", "Bilal ki june ki tankhwah de do"):  # already paid
        again = await _say(client, h, text)
        assert not again.get("action_token") and "already paid" in again["reply"], (text, again["reply"])

    run = next(r for r in (await client.get("/api/payroll", headers=h)).json() if r["id"] == run_id)
    lines = {l["employee_name"]: l for l in run["lines"]}
    assert lines["Bilal Cashier"]["paid"] is True and lines["Bilal Cashier"]["paid_wallet"] == "jazzcash"
    assert lines["Ali Helper"]["paid"] is False and run["status"] == "finalized"
    reopen = await client.post(f"/api/payroll/{run_id}/reopen", headers=h)  # a salary of the month is paid
    assert reopen.status_code == 409 and "Bilal Cashier" in reopen.json()["detail"]

    pay = await client.post(f"/api/payroll/{run_id}/pay", json={"wallet": "cash"}, headers=h)  # the rest only
    assert pay.status_code == 200 and pay.json()["status"] == "paid"
    assert sorted(e["amount"] for e in await _salary_expenses(client, h)) == [25000, 25000]  # each paid once


@pytest.mark.asyncio
async def test_payroll_screen_pays_one_salary(client: AsyncClient, owner_headers, shop):
    """UC-07: the owner marks each salary paid from a chosen wallet."""
    h = owner_headers
    run_id = await _finalized_payroll(client, h, shop)
    staff = await client.post("/api/employees", json={  # joins after the month is finalized: not in this payroll
        "name": "Kamran Staff", "role_title": "Helper", "salary_type": "monthly", "salary_rate": 18000,
        "phone": "03007654321", "create_login": True, "username": "kamran_pay", "password": "password123"}, headers=h)
    assert staff.status_code == 200, staff.text
    login = await client.post("/api/auth/login", json={"username": "kamran_pay", "password": "password123"})
    emp_h = {"Authorization": f"Bearer {login.json()['access_token']}"}
    refused = await client.post(f"/api/payroll/{run_id}/lines/{shop['Ali Helper']}/pay", json={"wallet": "cash"},
                                headers=emp_h)
    assert refused.status_code == 403  # paying salaries is for the owner only
    one = await client.post(f"/api/payroll/{run_id}/lines/{shop['Ali Helper']}/pay", json={"wallet": "bank"}, headers=h)
    assert one.status_code == 200, one.text
    twice = await client.post(f"/api/payroll/{run_id}/lines/{shop['Ali Helper']}/pay", json={"wallet": "bank"}, headers=h)
    assert twice.status_code == 409
    assert [(e["amount"], e["payment_method"]) for e in await _salary_expenses(client, h)] == [(25000, "bank")]


@pytest.mark.parametrize("text", [
    "15000 ka kharcha salary mein likho",
    "salary ka kharcha 15000 likh do",
    "Bilal ki tankhwah ka 25000 kharcha likho",
])
@pytest.mark.asyncio
async def test_salary_is_never_recorded_as_a_plain_expense(client: AsyncClient, owner_headers, shop, text):
    """Salary is paid only through payroll (UC-07, Table 4.16). Written down as an expense, payroll would pay
    it again at the end of the month."""
    await _finalized_payroll(client, owner_headers, shop)
    res = await _say(client, owner_headers, text)
    assert res["intent"] == "pay_salary", (text, res["intent"], res["reply"])
    assert res.get("entities", {}).get("category") is None, res["entities"]


@pytest.mark.asyncio
async def test_daily_wage_of_casual_labour_is_still_an_expense(client: AsyncClient, owner_headers, shop):
    """A mazdoor's dihari is not an employee's salary: it stays an ordinary shop expense."""
    res = await _say(client, owner_headers, "mazdoor ki dihari 1500 ka kharcha")
    assert res["intent"] == "add_expense" and res.get("action_token"), res["reply"]


@pytest.mark.parametrize("text,change,still_due", [
    ("1000 ka note diya 1200 ka bill", 0, 200),     # the customer still owes 200
    ("1,000 ka note 350 ka bill", 650, 0),
    ("ek hazar ka note aur saarhe teen sau ka bill", 650, 0),
    ("1000 ka note diya aur 350 ka bill bana kitne wapas karne hain", 650, 0),
])
@pytest.mark.asyncio
async def test_change_calculation(client: AsyncClient, owner_headers, text, change, still_due):
    e = (await _say(client, owner_headers, text))["entities"]
    assert (e.get("change"), e.get("still_due")) == (change, still_due), e


# ── Other commands ─────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_whatsapp_reminder_names_this_shop_and_needs_a_balance(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    res = await _say(client, h, "Ali ko whatsapp pe yaad dehani bhejo")
    url = urllib.parse.unquote(res["whatsapp_url"] or "")
    assert "Owner Store" in url and "Ahmad General Store" not in url and "احمد جنرل سٹور" not in url
    nothing_due = await _say(client, h, "Bilal Ahmed ko whatsapp pe yaad dehani bhejo")
    assert not nothing_due.get("whatsapp_url")


@pytest.mark.asyncio
async def test_add_customer_and_product_details(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    assert not (await _say(client, h, "naya customer Ali add karo")).get("action_token")  # already a customer
    assert (await _say(client, h, "naya customer Usman +923001234567"))["entities"]["phone"] == "03001234567"
    assert (await _say(client, h, "naya customer Usman Ghani ka khata kholo"))["entities"]["name"] == "Usman Ghani"
    no_price = await _say(client, h, "naya product Surf add karo")  # never invent a price
    assert not no_price.get("action_token") and no_price.get("follow_up_prompt") == "ASK_AMOUNT"
    soap = (await _say(client, h, "naya product sabun 50 rupay ka piece"))["entities"]
    assert (soap["product"], soap["unit"], soap["price"]) == ("sabun", "piece", 50)


@pytest.mark.parametrize("context", [
    {"pending_intent": "ASK_CUSTOMER_FOR_PAYMENT"}, {"pending_intent": "ASK_QUANTITY"},
    {"pending_intent": "ASK_PRODUCT_FOR_SALE"},
])
@pytest.mark.asyncio
async def test_empty_follow_up_context_does_not_invent_a_sale(client: AsyncClient, owner_headers, shop, context):
    assert not (await _say(client, owner_headers, "haan", context)).get("action_token")


@pytest.mark.asyncio
async def test_oversized_command_is_rejected(client: AsyncClient, owner_headers):
    r = await client.post("/api/ai/intent", json={"text": "Ali ne 500 diye " + "x" * 100_000}, headers=owner_headers)
    assert r.status_code == 422


# ── Confirmation ───────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_confirm_saves_exactly_what_was_shown(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    res = await _say(client, h, "2 kilo cheeni 250 rupay mein becho")
    done = await _confirm(client, h, res)
    assert done.status_code == 200
    order = (await client.get("/api/orders", headers=h)).json()[0]
    assert order["total_amount"] == res["entities"]["estimated_total"] == 250
    assert "Rs. 250" in done.json()["reply"]


@pytest.mark.asyncio
async def test_confirm_refuses_when_the_match_changed(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    res = await _say(client, h, "Ali ne 500 rupay diye")
    await client.post("/api/customers", json={"name": "Ali", "phone": "03219995000"}, headers=h)  # now two Alis
    done = await _confirm(client, h, res)
    assert done.status_code == 409
    assert await _balance(client, h, shop["Ali"]) == 1200  # nobody was credited


@pytest.mark.asyncio
async def test_failed_save_is_an_error_and_the_token_stays_usable(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    res = await _say(client, h, "Ali ko 50 kilo cheeni do")
    sold = await client.post("/api/orders", json={"line_items": [{"product_id": shop["Sugar"], "quantity": 60}],
                                                  "payment_method": "cash"}, headers=h)
    assert sold.status_code == 200, sold.text
    first = await _confirm(client, h, res)  # only 40 kg left
    assert first.status_code == 409, first.text
    await client.post("/api/products/adjust-stock", json={"product_id": shop["Sugar"], "quantity_change": 60}, headers=h)
    again = await _confirm(client, h, res)
    assert again.status_code == 200, again.text


@pytest.mark.asyncio
async def test_result_says_whether_it_worked(client: AsyncClient, owner_headers, shop):
    """The app's history shows a green tick only for what worked, so every result says so."""
    h = owner_headers
    cases = {
        "Ali ka khata batao": True,               # an answer
        "Ali ne 500 rupay diye": True,            # a proposal ready to confirm
        "1000 ka note 350 ka bill": True,
        "konsa maal khatam hone wala hai": True,  # "all stock is fine" is still an answer
        "Sajid ka balance batao": False,          # nobody called Sajid
        "Ali ne 500 nahi diye": False,            # blocked: says "not"
        "2 kilo cheeni udhaar becho": False,      # waiting for a customer's name
        "Ali ko 500 kilo cheeni do": False,       # more than the stock
        "bill bhejo": False,                      # whose bill? nothing found
        "hello": False,                           # not understood
    }
    got = {text: (await _say(client, h, text)).get("ok") for text in cases}
    assert got == cases
    done = await _confirm(client, h, await _say(client, h, "Ali ne 500 rupay diye"))
    assert done.status_code == 200 and done.json()["ok"] is True


# ── Found on the phone (5 Dec 2026) ───────────────────────────────────────────
@pytest.mark.asyncio
async def test_money_given_to_a_customer_is_never_a_payment_received(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    for text in ("Ali ko 750 cash se diye",       # "cash se" is the wallet, not "from Ali"
                 "Ali ko 500 jazzcash se bheje",
                 "Ali ko 750 cash se do",
                 "علی کو 500 کیش سے دیے"):     # the intent model is unsure of this one
        res = await _say(client, h, text)
        assert not res.get("action_token"), (text, res["intent"], res.get("confirm_message"))
        assert "Ali" in res["reply"] and "پروڈکٹ" not in res["reply"], (text, res["reply"])  # not "which product?"
    paid = await _say(client, h, "Ali ne 500 cash se diye")  # Ali paid the shop
    assert paid["intent"] == "record_payment" and paid.get("action_token")


@pytest.mark.asyncio
async def test_an_advance_is_said_as_an_advance(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    over = await _say(client, h, "Ali ne 2000 rupay diye")  # Ali owes 1,200
    assert over.get("action_token") and "800" in over["confirm_message"], over["confirm_message"]
    assert (await _confirm(client, h, over)).status_code == 200
    assert await _balance(client, h, shop["Ali"]) == -800
    khata = await _say(client, h, "Ali ka khata batao")
    assert "-800" not in khata["reply"] and "800" in khata["reply"], khata["reply"]
    assert khata["entities"].get("advance") == 800
    more = await _say(client, h, "Ali ne 500 diye")  # owes nothing now: all of it would be advance
    assert "ایڈوانس" in more["confirm_message"] and "advance" in more["confirm_message"], more["confirm_message"]


@pytest.mark.parametrize("urdu,roman,same", [
    ("علوی", "alvi", True), ("علوی", "alavi", True), ("علوی", "ali", False), ("علی", "alvi", False),
    ("محمد", "muhammad", True), ("خان", "khan", True), ("بھٹی", "bhatti", True), ("قریشی", "qureshi", True),
    ("چوہدری", "chaudhry", True), ("زبیر", "zubair", True), ("حمزہ", "hamza", True), ("دن", "dino", False),
    ("محمد", "mahmood", False),  # a long vowel is written in Urdu: Mahmood is محمود
])
def test_urdu_and_roman_spellings_of_a_name(urdu, roman, same):
    from app.services.ai_service import _sounds_same
    assert _sounds_same(urdu, roman) is same


@pytest.mark.asyncio
async def test_customer_named_in_the_other_script(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    for name, phone in (("Kashif Alvi", "03061112224"), ("نوید بھٹی", "03071112225")):
        r = await client.post("/api/customers", json={"name": name, "phone": phone, "opening_balance": 300}, headers=h)
        assert r.status_code in (200, 201), r.text
    cases = {
        "علوی کا کھاتہ بتاؤ": "Kashif Alvi",
        "علوی کا خاطہ بتاؤ": "Kashif Alvi",  # speech-to-text spells کھاتہ as خاطہ
        "Bhatti ka khata batao": "نوید بھٹی",
        "علی کا کھاتہ بتاؤ": "Ali",           # Ali is not Alvi
    }
    got = {text: (await _say(client, h, text))["entities"].get("person") for text in cases}
    assert got == cases
