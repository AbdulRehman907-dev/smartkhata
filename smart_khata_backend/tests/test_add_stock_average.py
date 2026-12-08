"""Add Stock takes the buying price paid, the selling price and the wallet that paid (the owner's request, 7 Dec 2026).
The buying price becomes the average of the stock on hand and the new stock, weighted by quantity. The money paid is a
stock purchase in the Cash Book, never a cost in profit: the cost counts when the goods are sold."""
import pytest  # type: ignore
from datetime import datetime, timedelta, timezone
from httpx import AsyncClient  # type: ignore
from app.database import get_database, set_current_shop, reset_current_shop
from tests.conftest import shop_of

TODAY = (datetime.now(timezone.utc) + timedelta(hours=5)).strftime("%Y-%m-%d")  # the shop's day, in Pakistan time


async def _rice(client, h, name="Basmati Rice", stock=10.0, buy=80.0):
    res = await client.post("/api/products", json={"name": name, "category": "Grocery", "unit": "kg",
                                                   "buying_price": buy, "selling_price": 100.0, "current_stock": stock},
                            headers=h)
    assert res.status_code == 200, res.text
    return res.json()


async def _add(client, h, pid, qty, **fields):
    return await client.post("/api/products/adjust-stock",
                             json={"product_id": pid, "quantity_change": qty, "reason": "purchase_restock", **fields},
                             headers=h)


async def _product(client, h, pid):
    return (await client.get(f"/api/products/{pid}", headers=h)).json()


async def _expenses(client, h):
    return (await client.get("/api/cashbook/expenses", headers=h)).json()


async def test_add_stock_averages_the_buying_price(client: AsyncClient, owner_headers):
    h = owner_headers
    rice = await _rice(client, h)
    res = await _add(client, h, rice["id"], 50, buying_price=100)
    assert res.status_code == 200, res.text
    assert res.json()["buying_price"] == 96.67  # (10 x 80 + 50 x 100) / 60
    prod = await _product(client, h, rice["id"])
    assert (prod["current_stock"], prod["buying_price"]) == (60.0, 96.67)


async def test_a_decimal_quantity_rounds_to_paisa(client: AsyncClient, owner_headers):
    h = owner_headers
    rice = await _rice(client, h)
    res = await _add(client, h, rice["id"], 2.5, buying_price=81, paid_from="cash")
    assert res.status_code == 200, res.text
    assert (await _product(client, h, rice["id"]))["buying_price"] == 80.2  # (800 + 202.5) / 12.5
    assert [e["amount"] for e in await _expenses(client, h)] == [202.5]


async def test_no_buying_price_keeps_the_price(client: AsyncClient, owner_headers):
    h = owner_headers
    rice = await _rice(client, h)
    res = await _add(client, h, rice["id"], 5)
    assert res.status_code == 200, res.text
    prod = await _product(client, h, rice["id"])
    assert (prod["current_stock"], prod["buying_price"], prod["selling_price"]) == (15.0, 80.0, 100.0)
    assert await _expenses(client, h) == []


async def test_old_stock_or_price_of_zero_uses_the_new_price(client: AsyncClient, owner_headers):
    h = owner_headers
    empty = await _rice(client, h, name="Rice (sold out)", stock=0.0)
    unpriced = await _rice(client, h, name="Rice (no price)", buy=0.0)
    for prod in (empty, unpriced):
        res = await _add(client, h, prod["id"], 10, buying_price=90)
        assert res.status_code == 200, res.text
        assert (await _product(client, h, prod["id"]))["buying_price"] == 90.0, prod["name"]


async def test_old_stock_below_zero_counts_as_zero(client: AsyncClient, owner_headers):
    h = owner_headers
    rice = await _rice(client, h)
    token = set_current_shop(shop_of(h))
    try:  # an old record, saved before stock could not go below zero
        await get_database()["products"].update_one({"_id": rice["id"]}, {"$set": {"current_stock": -3.0}})
    finally:
        reset_current_shop(token)
    res = await _add(client, h, rice["id"], 10, buying_price=90)
    assert res.status_code == 200, res.text
    prod = await _product(client, h, rice["id"])
    assert (prod["current_stock"], prod["buying_price"]) == (7.0, 90.0)


async def test_a_typed_selling_price_applies_to_all_stock(client: AsyncClient, owner_headers):
    h = owner_headers
    rice = await _rice(client, h)
    res = await _add(client, h, rice["id"], 5, selling_price=110)
    assert res.status_code == 200, res.text
    prod = await _product(client, h, rice["id"])
    assert (prod["selling_price"], prod["buying_price"]) == (110.0, 80.0)


async def test_paid_stock_is_a_purchase_in_the_cash_book_not_a_cost_in_profit(client: AsyncClient, owner_headers):
    h = owner_headers
    rice = await _rice(client, h)
    res = await _add(client, h, rice["id"], 50, buying_price=100, paid_from="jazzcash")
    assert res.status_code == 200, res.text
    [entry] = await _expenses(client, h)
    assert (entry["category"], entry["amount"], entry["payment_method"], entry["note"]) == \
        ("purchases", 5000.0, "jazzcash", "Stock bought: 50 kg Basmati Rice")
    ledger = (await client.get("/api/cashbook/ledger", headers=h)).json()
    assert ledger["wallet_balances"]["jazzcash"] == -5000.0  # no balance check, the same as a supplier delivery
    summary = (await client.get(f"/api/reports/summary?start_date={TODAY}&end_date={TODAY}", headers=h)).json()
    assert summary["total_expenses"] == 0.0


async def test_paid_without_a_price_uses_the_current_price(client: AsyncClient, owner_headers):
    h = owner_headers
    rice = await _rice(client, h)
    res = await _add(client, h, rice["id"], 5, paid_from="cash")
    assert res.status_code == 200, res.text
    assert [(e["category"], e["amount"]) for e in await _expenses(client, h)] == [("purchases", 400.0)]  # 5 x Rs. 80
    assert (await _product(client, h, rice["id"]))["buying_price"] == 80.0


async def test_not_paid_saves_no_cash_book_entry(client: AsyncClient, owner_headers):
    h = owner_headers
    rice = await _rice(client, h)
    for paid_from in (None, "not_paid"):
        res = await _add(client, h, rice["id"], 5, buying_price=90, paid_from=paid_from)
        assert res.status_code == 200, res.text
    assert await _expenses(client, h) == []
    assert (await _product(client, h, rice["id"]))["current_stock"] == 20.0


async def test_refused_inputs(client: AsyncClient, owner_headers):
    h = owner_headers
    rice = await _rice(client, h)
    refused = [(-2, {"buying_price": 90}), (-2, {"selling_price": 120}), (-2, {"paid_from": "cash"}),
               (5, {"paid_from": "wallet9"}), (5, {"buying_price": -1}), (5, {"selling_price": -1})]
    for qty, fields in refused:
        res = await _add(client, h, rice["id"], qty, **fields)
        assert res.status_code == 400, (qty, fields, res.status_code, res.text)
    prod = await _product(client, h, rice["id"])
    assert (prod["current_stock"], prod["buying_price"], prod["selling_price"]) == (10.0, 80.0, 100.0)
    assert await _expenses(client, h) == []


async def _deliver(client, h, lines):
    sup = (await client.post("/api/suppliers", json={"name": "Farooq Traders", "phone": "0300"}, headers=h)).json()
    return await client.post("/api/suppliers/purchase-orders",
                             json={"supplier_id": sup["id"], "amount_paid_now": 0, "line_items": lines}, headers=h)


# A supplier delivery keeps the newest buying price (SDD 6.2). Only Add Stock averages: the owner kept SDD 6.2 for
# deliveries on 8 Dec 2026.
async def test_a_delivery_sets_the_newest_buying_price(client: AsyncClient, owner_headers):
    h = owner_headers
    rice = await _rice(client, h)
    res = await _deliver(client, h, [{"product_id": rice["id"], "quantity": 50, "unit_cost": 100}])
    assert res.status_code == 200, res.text
    prod = await _product(client, h, rice["id"])
    assert (prod["current_stock"], prod["buying_price"]) == (60.0, 100.0)  # not the average, 96.67


async def test_the_same_product_twice_in_a_delivery_keeps_the_last_price(client: AsyncClient, owner_headers):
    h = owner_headers
    rice = await _rice(client, h)
    res = await _deliver(client, h, [{"product_id": rice["id"], "quantity": 10, "unit_cost": 100},
                                     {"product_id": rice["id"], "quantity": 20, "unit_cost": 70}])
    assert res.status_code == 200, res.text
    prod = await _product(client, h, rice["id"])
    assert (prod["current_stock"], prod["buying_price"]) == (40.0, 70.0)
