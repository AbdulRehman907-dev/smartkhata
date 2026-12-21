"""New Sale (POS) with an open cart, and walk-in (one-time) customers (16 Dec 2026).

A customer at the counter asks for items one by one, changes or removes one, and the shopkeeper saves the
whole cart as one order. The cart lives in the app; POST /api/ai/cart reads one spoken command against it and
returns the new cart without saving anything. A customer who is not in the customer list is a walk-in: the
order is saved with their name (if given), no customer record and no khata entry, and it must be paid in full.
"""
import pytest  # type: ignore
import pytest_asyncio  # type: ignore
from httpx import AsyncClient  # type: ignore

PRODUCTS = [  # name, Urdu name, unit, price, stock
    ("Basmati Rice", "چاول", "kg", 300, 80), ("Sugar", "چینی", "kg", 150, 100), ("Cooking Oil", "تیل", "litre", 550, 50),
    ("Lux Soap", "صابن", "piece", 120, 60), ("Masoor Daal", "دال مسور", "kg", 320, 30), ("Eggs", "انڈے", "piece", 25, 300),
]
CUSTOMERS = [("Ali Raza", "03211234567", 800), ("Noor Bibi", "03061234500", 0)]


@pytest_asyncio.fixture
async def shop(client: AsyncClient, owner_headers):
    ids = {}
    for name, urdu, unit, price, stock in PRODUCTS:
        r = await client.post("/api/products", json={"name": name, "urdu_name": urdu, "category": "G", "unit": unit,
                                                     "buying_price": price * 0.8, "selling_price": price,
                                                     "current_stock": stock}, headers=owner_headers)
        assert r.status_code == 200, r.text
        ids[name] = r.json()["id"]
    for name, phone, balance in CUSTOMERS:
        r = await client.post("/api/customers", json={"name": name, "phone": phone, "opening_balance": balance},
                              headers=owner_headers)
        assert r.status_code in (200, 201), r.text
        ids[name] = r.json()["id"]
    return ids


async def _cart(client, h, text, cart=None, customer_id=None):
    r = await client.post("/api/ai/cart", json={"text": text, "cart": cart or [], "customer_id": customer_id}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _qty(res, ids, name):
    return {line["product_id"]: line["quantity"] for line in res["cart"]}.get(ids[name])


def _send(res):
    return [{"product_id": line["product_id"], "quantity": line["quantity"]} for line in res["cart"]]


# ---------------------------------------------------------------------------
# Walk-in orders (POST /api/orders)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_walk_in_cash_order_keeps_the_name_and_makes_no_customer(client, owner_headers, shop):
    before = (await client.get("/api/customers", headers=owner_headers)).json()
    r = await client.post("/api/orders", json={
        "line_items": [{"product_id": shop["Basmati Rice"], "quantity": 2}, {"product_id": shop["Sugar"], "quantity": 3}],
        "payment_method": "cash", "customer_name": "  Ahmed   Khan ", "client_id": "order_walkin_1",
    }, headers=owner_headers)
    assert r.status_code == 200, r.text
    order = r.json()
    assert order["customer_id"] is None and order["customer_name"] == "Ahmed Khan"
    assert order["total_amount"] == 1050 and order["amount_paid_now"] == 1050 and order["amount_added_to_khata"] == 0
    after = (await client.get("/api/customers", headers=owner_headers)).json()
    assert len(after) == len(before)  # no permanent customer record
    assert sum(c["balance_due"] for c in after) == sum(c["balance_due"] for c in before)  # no khata entry
    rice = (await client.get(f"/api/products/{shop['Basmati Rice']}", headers=owner_headers)).json()
    assert rice["current_stock"] == 78  # stock moves as for any cash sale
    cash = (await client.get("/api/cashbook/ledger", headers=owner_headers)).json()
    assert cash["wallet_balances"]["cash"] >= 1050


@pytest.mark.asyncio
async def test_walk_in_without_a_name_and_old_app_label(client, owner_headers, shop):
    for name in (None, "Walk-in Customer", ""):
        r = await client.post("/api/orders", json={"line_items": [{"product_id": shop["Sugar"], "quantity": 1}],
                                                   "payment_method": "jazzcash", "customer_name": name},
                              headers=owner_headers)
        assert r.status_code == 200, r.text
        assert r.json()["customer_name"] is None and r.json()["wallet"] == "jazzcash"


@pytest.mark.asyncio
@pytest.mark.parametrize("method,paid", [("credit", 0), ("partial", 100)])
async def test_walk_in_credit_or_partial_is_refused(client, owner_headers, shop, method, paid):
    r = await client.post("/api/orders", json={"line_items": [{"product_id": shop["Sugar"], "quantity": 2}],
                                               "payment_method": method, "amount_paid_now": paid,
                                               "customer_name": "Ahmed"}, headers=owner_headers)
    assert r.status_code == 400
    assert "walk-in" in r.json()["detail"].lower() and "add them as a customer" in r.json()["detail"]
    sugar = (await client.get(f"/api/products/{shop['Sugar']}", headers=owner_headers)).json()
    assert sugar["current_stock"] == 100  # nothing moved


@pytest.mark.asyncio
async def test_known_customer_name_wins_over_a_typed_name(client, owner_headers, shop):
    r = await client.post("/api/orders", json={"line_items": [{"product_id": shop["Sugar"], "quantity": 2}],
                                               "payment_method": "credit", "customer_id": shop["Ali Raza"],
                                               "customer_name": "Someone Else"}, headers=owner_headers)
    assert r.status_code == 200, r.text
    assert r.json()["customer_name"] == "Ali Raza" and r.json()["amount_added_to_khata"] == 300


@pytest.mark.asyncio
async def test_walk_in_order_syncs_once_from_the_offline_queue(client, owner_headers, shop):
    order = {"line_items": [{"product_id": shop["Eggs"], "quantity": 12}], "payment_method": "cash",
             "customer_name": "Bashir", "client_id": "order_offline_walkin"}
    for _ in range(2):
        r = await client.post("/api/sync/push", json={"orders": [order]}, headers=owner_headers)
        assert r.status_code == 200, r.text
    eggs = (await client.get(f"/api/products/{shop['Eggs']}", headers=owner_headers)).json()
    assert eggs["current_stock"] == 288
    orders = (await client.get("/api/orders", headers=owner_headers)).json()
    synced = [o for o in orders if o.get("client_id") == "order_offline_walkin"]
    assert len(synced) == 1 and synced[0]["customer_name"] == "Bashir"


@pytest.mark.asyncio
async def test_walk_in_invoice_pdf(client, owner_headers, shop):
    r = await client.post("/api/orders", json={"line_items": [{"product_id": shop["Sugar"], "quantity": 1}],
                                               "payment_method": "cash", "customer_name": "Ahmed <b>"},
                          headers=owner_headers)
    pdf = await client.get(f"/api/invoice/{r.json()['id']}/pdf", headers=owner_headers)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"


# ---------------------------------------------------------------------------
# One cart, many voice commands (POST /api/ai/cart)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_customer_adds_items_one_by_one_then_edits_and_removes(client, owner_headers, shop):
    h = owner_headers
    res = await _cart(client, h, "2 kg chawal daal do")
    assert res["action"] == "add" and res["ok"] and _qty(res, shop, "Basmati Rice") == 2
    assert not any(line["product_name"] == "Masoor Daal" for line in res["cart"])  # 'daal do' is 'put', not the lentil
    res = await _cart(client, h, "3 kilo cheeni bhi", _send(res))
    assert _qty(res, shop, "Sugar") == 3 and _qty(res, shop, "Basmati Rice") == 2 and res["total"] == 1050
    res = await _cart(client, h, "aur 1 litre tel aur 2 sabun", _send(res))
    assert _qty(res, shop, "Cooking Oil") == 1 and _qty(res, shop, "Lux Soap") == 2 and len(res["cart"]) == 4
    res = await _cart(client, h, "cheeni 2 kg kar do", _send(res))
    assert res["action"] == "set" and _qty(res, shop, "Sugar") == 2
    res = await _cart(client, h, "rice hata do", _send(res))
    assert res["action"] == "remove" and _qty(res, shop, "Basmati Rice") is None
    assert res["total"] == 2 * 150 + 550 + 2 * 120
    # Nothing was saved: no order, no stock moved.
    assert (await client.get("/api/orders", headers=h)).json() == []
    rice = (await client.get(f"/api/products/{shop['Basmati Rice']}", headers=h)).json()
    assert rice["current_stock"] == 80


@pytest.mark.asyncio
async def test_same_item_again_adds_to_its_line(client, owner_headers, shop):
    res = await _cart(client, owner_headers, "2 kilo cheeni aur do", [{"product_id": shop["Sugar"], "quantity": 3}])
    assert _qty(res, shop, "Sugar") == 5 and len(res["cart"]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("text,expected", [
    # Roman Urdu
    ("2 kilo cheeni aur daal do", ("add", 5)), ("cheeni 1 kilo kar do", ("set", 1)), ("cheeni hata do", ("remove", None)),
    ("cheeni nikal do", ("remove", None)), ("cheeni nahi chahiye", ("remove", None)), ("1 kilo cheeni kam karo", ("set", 2)),
    ("cheeni mat daalo", ("remove", None)),
    # Urdu
    ("دو کلو چینی اور ڈال دو", ("add", 5)), ("چینی ایک کلو کر دو", ("set", 1)), ("چینی ہٹا دو", ("remove", None)),
    ("چینی نکال دو", ("remove", None)), ("چینی نہیں چاہیے", ("remove", None)),
    # Punjabi
    ("do kilo cheeni hor pa do", ("add", 5)), ("cheeni kadd do", ("remove", None)), ("چینی کڈھ دے", ("remove", None)),
    ("cheeni ik kilo kar de", ("set", 1)),
    # English
    ("add 2 kg sugar", ("add", 5)), ("make sugar 1 kg", ("set", 1)), ("change sugar to 4 kg", ("set", 4)),
    ("remove sugar", ("remove", None)), ("delete the sugar", ("remove", None)),
])
async def test_add_edit_remove_in_four_languages(client, owner_headers, shop, text, expected):
    res = await _cart(client, owner_headers, text, [{"product_id": shop["Sugar"], "quantity": 3},
                                                    {"product_id": shop["Lux Soap"], "quantity": 1}])
    action, qty = expected
    assert res["ok"], res["reply"]
    assert res["action"] == action, (text, res["action"], res["reply"])
    assert _qty(res, shop, "Sugar") == qty, (text, res["cart"])
    assert _qty(res, shop, "Lux Soap") == 1  # the other line is untouched


@pytest.mark.asyncio
async def test_remove_part_of_a_line(client, owner_headers, shop):
    res = await _cart(client, owner_headers, "1 kilo cheeni nikal do", [{"product_id": shop["Sugar"], "quantity": 3}])
    assert res["action"] == "remove" and _qty(res, shop, "Sugar") == 2


@pytest.mark.asyncio
async def test_remove_or_change_something_not_in_the_cart(client, owner_headers, shop):
    res = await _cart(client, owner_headers, "tel hata do", [{"product_id": shop["Sugar"], "quantity": 3}])
    assert not res["ok"] and "not in the cart" in res["reply"] and _qty(res, shop, "Sugar") == 3
    res = await _cart(client, owner_headers, "cheeni kar do", [{"product_id": shop["Sugar"], "quantity": 3}])
    assert not res["ok"] and _qty(res, shop, "Sugar") == 3  # no quantity said: asks


@pytest.mark.asyncio
async def test_clear_the_cart(client, owner_headers, shop):
    for text in ("sab hata do", "cart khali karo", "سب ہٹا دو", "clear cart"):
        res = await _cart(client, owner_headers, text, [{"product_id": shop["Sugar"], "quantity": 3}])
        assert res["action"] == "clear" and res["cart"] == [], text


@pytest.mark.asyncio
async def test_more_than_the_stock_is_refused(client, owner_headers, shop):
    res = await _cart(client, owner_headers, "5 kilo cheeni aur", [{"product_id": shop["Sugar"], "quantity": 98}])
    assert not res["ok"] and "100" in res["reply"] and _qty(res, shop, "Sugar") == 98
    res = await _cart(client, owner_headers, "cheeni 101 kilo kar do", [{"product_id": shop["Sugar"], "quantity": 3}])
    assert not res["ok"] and _qty(res, shop, "Sugar") == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["bas", "bas itna hi", "ho gaya", "bill bana do", "بس", "ہو گیا", "that's all",
                                  "checkout", "bas kar, ho gaya", "order complete karo"])
async def test_done_reads_the_whole_cart_back(client, owner_headers, shop, text):
    cart = [{"product_id": shop["Sugar"], "quantity": 2}, {"product_id": shop["Basmati Rice"], "quantity": 2}]
    res = await _cart(client, owner_headers, text, cart)
    assert res["action"] == "checkout" and res["ok"], (text, res["reply"])
    assert "Sugar" in res["reply"] and "Basmati Rice" in res["reply"] and "900" in res["reply"]
    assert res["payment_method"] == "cash" and len(res["cart"]) == 2


@pytest.mark.asyncio
async def test_done_with_a_wallet_or_khata(client, owner_headers, shop):
    cart = [{"product_id": shop["Sugar"], "quantity": 2}]
    res = await _cart(client, owner_headers, "bas, jazzcash se", cart)
    assert res["payment_method"] == "jazzcash" and res["ok"]
    res = await _cart(client, owner_headers, "bas, Ali Raza ke khate mein likh do", cart)
    assert res["ok"] and res["payment_method"] == "credit" and res["customer"]["name"] == "Ali Raza"
    res = await _cart(client, owner_headers, "bas khate mein", cart, customer_id=shop["Noor Bibi"])
    assert res["ok"] and res["payment_method"] == "credit" and res["customer"]["name"] == "Noor Bibi"


@pytest.mark.asyncio
async def test_walk_in_on_khata_by_voice_is_refused_and_offers_to_add_the_customer(client, owner_headers, shop):
    cart = [{"product_id": shop["Sugar"], "quantity": 2}]
    res = await _cart(client, owner_headers, "bas, udhaar likh do", cart)
    assert not res["ok"] and res["needs_customer"] and "add them as a customer" in res["reply"]
    res = await _cart(client, owner_headers, "bas, Ahmed naam hai, khate mein", cart)
    assert not res["ok"] and res["needs_customer"] and res["walk_in_name"] == "Ahmed"


@pytest.mark.asyncio
@pytest.mark.parametrize("text,name", [("customer ka naam Ahmed Khan hai", "Ahmed Khan"), ("naam Bashir", "Bashir"),
                                       ("گاہک کا نام احمد ہے", "احمد"), ("walk in customer", None),
                                       ("one time customer, name Zahid", "Zahid")])
async def test_walk_in_customer_named_by_voice(client, owner_headers, shop, text, name):
    res = await _cart(client, owner_headers, text, [{"product_id": shop["Sugar"], "quantity": 2}])
    assert res["action"] == "customer" and res["ok"] and res["walk_in"], (text, res)
    assert res["walk_in_name"] == name and res["customer"] is None
    assert _qty(res, shop, "Sugar") == 2


@pytest.mark.asyncio
async def test_walk_in_name_said_earlier_is_read_back_at_checkout(client, owner_headers, shop):
    r = await client.post("/api/ai/cart", json={"text": "bas, jazzcash se", "walk_in_name": "Ahmed",
                                                "cart": [{"product_id": shop["Sugar"], "quantity": 2}]}, headers=owner_headers)
    res = r.json()
    assert res["ok"] and res["walk_in_name"] == "Ahmed" and "Ahmed (walk-in)" in res["reply"]
    assert res["payment_method"] == "jazzcash"


@pytest.mark.asyncio
async def test_known_customer_named_by_voice(client, owner_headers, shop):
    res = await _cart(client, owner_headers, "customer Ali Raza hai", [{"product_id": shop["Sugar"], "quantity": 2}])
    assert res["action"] == "customer" and res["customer"]["id"] == shop["Ali Raza"] and not res["walk_in"]


@pytest.mark.asyncio
async def test_total_question_and_unclear_command_change_nothing(client, owner_headers, shop):
    cart = [{"product_id": shop["Sugar"], "quantity": 2}]
    res = await _cart(client, owner_headers, "total kitna hua", cart)
    assert res["action"] == "none" and "300" in res["reply"] and _qty(res, shop, "Sugar") == 2
    res = await _cart(client, owner_headers, "mausam acha hai", cart)
    assert not res["ok"] and _qty(res, shop, "Sugar") == 2


@pytest.mark.asyncio
async def test_employee_can_use_the_cart(client, employee_headers, owner_headers, shop):
    res = await _cart(client, employee_headers, "2 kilo cheeni")
    assert res["ok"] and res["action"] == "add"


@pytest.mark.asyncio
async def test_cart_needs_a_login_and_ignores_unknown_products(client, owner_headers, shop):
    r = await client.post("/api/ai/cart", json={"text": "bas", "cart": []})
    assert r.status_code in (401, 403)
    res = await _cart(client, owner_headers, "total", [{"product_id": "nope", "quantity": 2}])
    assert res["cart"] == []


# ---------------------------------------------------------------------------
# A buyer who is not in the customer list, named by voice (17 Dec 2026)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["customer Tariq hai", "Tariq ke liye", "Tariq customer hai", "for Tariq",
                                  "Tariq ka order"])
async def test_unknown_buyer_named_becomes_a_named_walk_in(client, owner_headers, shop, text):
    res = await _cart(client, owner_headers, text, [{"product_id": shop["Sugar"], "quantity": 2}])
    assert res["ok"] and res["action"] == "customer" and res["walk_in"], (text, res)
    assert res["walk_in_name"] == "Tariq" and res["customer"] is None
    assert "not in the customer list" in res["reply"] and "naya customer Tariq" in res["reply"]


@pytest.mark.asyncio
async def test_unknown_buyer_in_an_item_command_keeps_the_items_and_the_name(client, owner_headers, shop):
    res = await _cart(client, owner_headers, "Tariq ko 2 kilo cheeni do")
    assert res["ok"] and res["action"] == "add" and _qty(res, shop, "Sugar") == 2
    assert res["walk_in_name"] == "Tariq" and res["walk_in"] and "not in the customer list" in res["reply"]


@pytest.mark.asyncio
async def test_known_buyer_in_an_item_command_is_selected(client, owner_headers, shop):
    res = await _cart(client, owner_headers, "Ali Raza ko 2 kilo cheeni do")
    assert res["ok"] and res["customer"]["id"] == shop["Ali Raza"] and not res["walk_in"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["bas, Tariq ke khate mein likh do", "طارق کے کھاتے میں لکھ دو بس"])
async def test_khata_for_an_unknown_buyer_names_them_and_offers_to_add_them(client, owner_headers, shop, text):
    res = await _cart(client, owner_headers, text, [{"product_id": shop["Sugar"], "quantity": 2}])
    assert not res["ok"] and res["needs_customer"] and res["walk_in_name"] in ("Tariq", "طارق")
    assert "is not in your customer list" in res["reply"] and "add them as a customer" in res["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text,name,phone", [
    ("naya customer Tariq", "Tariq", None), ("Tariq ko customer bana do", "Tariq", None),
    ("naya customer Tariq number 03001234567", "Tariq", "03001234567"), ("نیا کسٹمر طارق", "طارق", None),
    ("add new customer Tariq", "Tariq", None),
])
async def test_new_customer_by_voice_opens_the_form_and_saves_nothing(client, owner_headers, shop, text, name, phone):
    before = (await client.get("/api/customers", headers=owner_headers)).json()
    res = await _cart(client, owner_headers, text, [{"product_id": shop["Sugar"], "quantity": 2}])
    assert res["ok"] and res["action"] == "new_customer", (text, res)
    assert res["new_customer"]["name"] == name and res["new_customer"]["phone"] == phone
    assert _qty(res, shop, "Sugar") == 2  # the cart is kept
    after = (await client.get("/api/customers", headers=owner_headers)).json()
    assert len(after) == len(before)  # saved only when the app's form is saved


@pytest.mark.asyncio
async def test_new_customer_who_is_already_in_the_list(client, owner_headers, shop):
    res = await _cart(client, owner_headers, "naya customer Ali Raza")
    assert res["action"] == "customer" and res["customer"]["id"] == shop["Ali Raza"] and "already" in res["reply"]


@pytest.mark.asyncio
async def test_product_before_ko_is_not_taken_for_a_name(client, owner_headers, shop):
    res = await _cart(client, owner_headers, "cheeni ko 3 kilo kar do", [{"product_id": shop["Sugar"], "quantity": 2}])
    assert res["action"] == "set" and _qty(res, shop, "Sugar") == 3 and res["walk_in_name"] is None


# ---------------------------------------------------------------------------
# 22 Dec 2026: payment and discount by voice, one item instead of another, the credit limit, and a command that
# cannot be carried out leaving the cart as it was
# ---------------------------------------------------------------------------
CART2 = lambda ids: [{"product_id": ids["Sugar"], "quantity": 2}, {"product_id": ids["Basmati Rice"], "quantity": 1}]  # noqa: E731


@pytest.mark.asyncio
@pytest.mark.parametrize("text,wallet", [("cash", "cash"), ("jazzcash se", "jazzcash"), ("easypaisa se dega", "easypaisa"),
                                         ("کیش", "cash")])
async def test_payment_said_alone_sets_the_wallet(client, owner_headers, shop, text, wallet):
    res = await _cart(client, owner_headers, text, CART2(shop))
    assert res["ok"] and res["action"] == "payment" and res["payment_method"] == wallet, (text, res)
    assert _qty(res, shop, "Sugar") == 2 and res["total"] == 600


@pytest.mark.asyncio
@pytest.mark.parametrize("text,method,paid", [
    ("udhaar pe likh do", "credit", None), ("200 abhi baqi udhaar", "partial", 200), ("300 diye baqi khate mein", "partial", 300),
    ("bas 200 abhi baqi udhaar", "partial", 200),
])
async def test_credit_and_part_payment_said_for_a_customer(client, owner_headers, shop, text, method, paid):
    res = await _cart(client, owner_headers, text, CART2(shop), customer_id=shop["Noor Bibi"])
    assert res["ok"] and res["payment_method"] == method and res["paid_now"] == paid, (text, res)
    assert res["customer"]["id"] == shop["Noor Bibi"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["udhaar", "200 abhi baqi udhaar"])
async def test_credit_said_for_a_walk_in_is_refused(client, owner_headers, shop, text):
    res = await _cart(client, owner_headers, text, CART2(shop))
    assert not res["ok"] and res["needs_customer"] and res["payment_method"] is None
    assert _qty(res, shop, "Sugar") == 2


@pytest.mark.asyncio
async def test_known_customer_and_khata_in_one_command(client, owner_headers, shop):
    res = await _cart(client, owner_headers, "Noor Bibi ke khate mein", CART2(shop))
    assert res["ok"] and res["customer"]["id"] == shop["Noor Bibi"] and res["payment_method"] == "credit"


@pytest.mark.asyncio
@pytest.mark.parametrize("text,discount", [("50 rupay discount", 50), ("discount 50", 50), ("10 percent discount", 60),
                                           ("100 ki riayat", 100), ("discount hata do", 0)])
async def test_discount_by_voice(client, owner_headers, shop, text, discount):
    res = await _cart(client, owner_headers, text, CART2(shop))
    assert res["ok"] and res["action"] == "discount" and res["discount"] == discount, (text, res)
    assert _qty(res, shop, "Sugar") == 2 and _qty(res, shop, "Basmati Rice") == 1


@pytest.mark.asyncio
async def test_discount_more_than_the_bill_is_refused(client, owner_headers, shop):
    res = await _cart(client, owner_headers, "5000 ki riayat", CART2(shop))
    assert not res["ok"] and res["discount"] is None


@pytest.mark.asyncio
async def test_checkout_read_back_counts_the_discount(client, owner_headers, shop):
    r = await client.post("/api/ai/cart", json={"text": "bas", "cart": CART2(shop), "discount": 100}, headers=owner_headers)
    res = r.json()
    assert res["ok"] and res["action"] == "checkout" and "Rs. 500" in res["reply"] and "discount" in res["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text,new,qty", [("chawal ki jagah anday", "Eggs", 1), ("chawal ki jagah 3 kilo daal", "Masoor Daal", 3),
                                          ("2 litre oil instead of rice", "Cooking Oil", 2)])
async def test_one_item_instead_of_another(client, owner_headers, shop, text, new, qty):
    res = await _cart(client, owner_headers, text, CART2(shop))
    assert res["ok"] and res["action"] == "set", (text, res)
    assert _qty(res, shop, "Basmati Rice") is None and _qty(res, shop, new) == qty and _qty(res, shop, "Sugar") == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["chawal ki jagah 2 kilo cheeni", "2 kilo chawal aur 300 kilo cheeni"])
async def test_a_command_that_fails_leaves_the_cart_as_it_was(client, owner_headers, shop, text):
    res = await _cart(client, owner_headers, text, CART2(shop))
    assert not res["ok"], (text, res)
    assert _qty(res, shop, "Sugar") == 2 and _qty(res, shop, "Basmati Rice") == 1 and res["total"] == 600


@pytest.mark.asyncio
async def test_credit_limit_warns_the_owner_and_stops_an_employee(client, owner_headers, employee_headers, shop):
    r = await client.post("/api/customers", json={"name": "Kamran", "phone": "03001239876", "opening_balance": 0,
                                                  "credit_limit": 500}, headers=owner_headers)
    kamran = r.json()["id"]
    owner = await _cart(client, owner_headers, "bas udhaar", CART2(shop), customer_id=kamran)
    assert owner["ok"] and owner["payment_method"] == "credit" and "credit limit" in owner["reply"]
    staff = await _cart(client, employee_headers, "bas udhaar", CART2(shop), customer_id=kamran)
    assert not staff["ok"] and "Only the owner" in staff["reply"]
    within = await _cart(client, employee_headers, "bas udhaar", [{"product_id": shop["Sugar"], "quantity": 2}],
                         customer_id=kamran)
    assert within["ok"] and "credit limit" not in within["reply"]
