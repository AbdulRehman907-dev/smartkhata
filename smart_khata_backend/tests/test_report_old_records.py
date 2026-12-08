"""Reports must open when the shop has records with empty (null) fields, such as records saved by an older version of
the app. One such record made the summary, the dashboard, the cash book or the forecast fail with a server error, and
on 7 Dec 2026 the phone's Reports screen showed Rs. 0 everywhere while the shop's cash book itself was fine.
An empty amount counts as 0 and an empty list as no lines; the rest of the record still counts."""
import pytest  # type: ignore
from datetime import datetime, timedelta, timezone
from httpx import AsyncClient  # type: ignore
from app.database import get_database, set_current_shop, reset_current_shop
from tests.conftest import shop_of

NOW = datetime.now(timezone.utc)
TODAY = (NOW + timedelta(hours=5)).strftime("%Y-%m-%d")  # the shop's day, in Pakistan time
WHEN = NOW.isoformat()
SUMMARY = f"/api/reports/summary?start_date={TODAY}&end_date={TODAY}"
REPORTS = [SUMMARY, "/api/reports/dashboard", "/api/cashbook/ledger", "/api/forecast"]
# The product the old sales and returns are for, so the forecast reads their lines
ATTA = {"_id": "p-atta", "name": "Atta", "category": "Flour", "unit": "kg", "buying_price": 80.0,
        "selling_price": 120.0, "current_stock": 50.0, "low_stock_threshold": 5.0,
        "created_at": (NOW - timedelta(days=40)).isoformat()}


def _line(**fields):
    line = {"product_id": "p-atta", "product_name": "Atta", "quantity": 1.0, "buying_price": 80.0,
            "unit_price": 120.0, "line_total": 120.0}
    line.update(fields)
    return line


def _sale(**fields):
    sale = {"line_items": [_line()], "subtotal": 120.0, "discount": 0.0, "total_amount": 120.0,
            "payment_method": "cash", "amount_paid_now": 120.0, "created_at": WHEN}
    sale.update(fields)
    return sale


def _return(**fields):
    ret = {"order_id": "o-old", "lines": [{"product_id": "p-atta", "quantity": 1.0, "unit_price": 120.0,
                                           "buying_price": 80.0, "value": 120.0}],
           "total_value": 120.0, "cash_refund": 0.0, "created_at": WHEN}
    ret.update(fields)
    return ret


OLD_RECORDS = [
    pytest.param("orders", _sale(line_items=[_line(buying_price=None)]), id="sale line without a buying price"),
    pytest.param("orders", _sale(line_items=[_line(quantity=None)]), id="sale line without a quantity"),
    pytest.param("orders", _sale(line_items=None), id="sale without lines"),
    pytest.param("orders", _sale(total_amount=None), id="sale without a total"),
    pytest.param("orders", _sale(amount_paid_now=None), id="sale without the amount paid"),
    pytest.param("orders", _sale(created_at=None), id="sale without a date"),
    pytest.param("returns", _return(lines=[{"product_id": "p-atta", "quantity": 1.0, "buying_price": None}]),
                 id="return line without a buying price"),
    pytest.param("returns", _return(lines=None), id="return without lines"),
    pytest.param("returns", _return(total_value=None), id="return without a value"),
    pytest.param("expenses", {"category": "misc", "amount": None, "payment_method": "cash", "note": "x", "date": WHEN},
                 id="expense without an amount"),
    pytest.param("expenses", {"category": None, "amount": 50.0, "payment_method": "cash", "note": "x", "date": WHEN},
                 id="expense without a category"),
    pytest.param("expenses", {"category": "misc", "amount": 50.0, "payment_method": "cash", "note": "x", "date": None},
                 id="expense without a date"),
    pytest.param("customer_payments", {"customer_id": "c-old", "amount": None, "payment_method": "cash", "date": WHEN},
                 id="customer payment without an amount"),
    pytest.param("products", {"name": "Old Ghee", "category": "Ghee", "unit": "piece", "buying_price": None,
                              "selling_price": 650.0, "current_stock": None, "low_stock_threshold": None},
                 id="product without stock or a low-stock level"),
]


async def _plant(headers, collection, doc):
    """Saves a record straight into the shop's data, the way an older version of the app left it."""
    token = set_current_shop(shop_of(headers))
    try:
        await get_database()[collection].insert_one(dict(doc))
    finally:
        reset_current_shop(token)


@pytest.mark.parametrize("collection,doc", OLD_RECORDS)
async def test_every_report_opens_with_an_old_record(client: AsyncClient, owner_headers, collection, doc):
    await _plant(owner_headers, "products", ATTA)
    await _plant(owner_headers, collection, doc)
    for path in REPORTS:
        res = await client.get(path, headers=owner_headers)
        assert res.status_code == 200, f"{path.split('?')[0]}: {res.status_code} {res.text[:200]}"


async def test_an_empty_amount_counts_as_nothing_and_the_rest_still_counts(client: AsyncClient, owner_headers):
    await _plant(owner_headers, "orders", _sale(line_items=[_line(buying_price=None)]))
    await _plant(owner_headers, "expenses", {"category": "misc", "amount": None, "payment_method": "cash",
                                             "note": "old", "date": WHEN})
    await _plant(owner_headers, "expenses", {"category": "operations", "amount": 300.0, "payment_method": "cash",
                                             "note": "chai", "date": WHEN})
    await _plant(owner_headers, "customer_payments", {"customer_id": "c-old", "amount": None,
                                                      "payment_method": "cash", "date": WHEN})

    summary = (await client.get(SUMMARY, headers=owner_headers)).json()
    assert summary["total_revenue"] == 120.0
    assert summary["cost_of_goods_sold"] == 0.0  # the sale's cost was never saved
    assert summary["total_expenses"] == 300.0
    assert summary["net_profit"] == -180.0

    dashboard = (await client.get("/api/reports/dashboard", headers=owner_headers)).json()
    assert dashboard["today_revenue"] == 120.0
    assert dashboard["cash_collected"] == 120.0

    ledger = (await client.get("/api/cashbook/ledger", headers=owner_headers)).json()
    assert ledger["total_inflow"] == 120.0
    assert ledger["total_outflow"] == 300.0
    assert ledger["wallet_balances"]["cash"] == -180.0


async def test_the_cash_book_never_shows_the_word_none(client: AsyncClient, owner_headers):
    await _plant(owner_headers, "customer_payments", {"customer_id": "c-old", "amount": 500.0, "payment_method": None,
                                                      "note": None, "date": WHEN})
    await _plant(owner_headers, "expenses", {"category": None, "amount": 50.0, "payment_method": None, "note": None,
                                             "date": WHEN})
    entries = (await client.get("/api/cashbook/ledger", headers=owner_headers)).json()["entries"]
    shown = [(e["category"], e["description"], e["payment_method"]) for e in entries]
    assert all("None" not in " ".join(row) for row in shown), shown
    assert ("khata_payment", "Customer Payment (Khata payment)", "cash") in shown
    assert any(row[0] == "misc" and row[2] == "cash" for row in shown), shown
