"""The dashboard's This Week / This Month / All Time cards come from the server's report, which counts every order
in the period. They used to be added up in the app from the latest 100 orders only, so a busy demo store (about
100 orders a week) showed one week as "All Time" (13 Dec 2026)."""
import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_the_period_report_counts_every_order_and_what_was_paid_at_sale(client: AsyncClient, owner_headers):
    h = owner_headers
    p = (await client.post("/api/products", json={"name": "Sugar", "category": "G", "unit": "kg", "buying_price": 80,
                                                  "selling_price": 100, "current_stock": 1000}, headers=h)).json()
    c = (await client.post("/api/customers", json={"name": "Ali"}, headers=h)).json()
    for i in range(150):  # more than the 100 orders the order list returns
        body = {"line_items": [{"product_id": p["id"], "quantity": 1}], "payment_method": "cash"}
        if i % 3 == 1:
            body.update(payment_method="credit", customer_id=c["id"])
        elif i % 3 == 2:
            body.update(payment_method="partial", customer_id=c["id"], amount_paid_now=40)
        r = await client.post("/api/orders", json=body, headers=h)
        assert r.status_code == 200, r.text
    assert len((await client.get("/api/orders", headers=h)).json()) == 100

    r = (await client.get("/api/reports/summary?start_date=2000-01-01&end_date=2099-12-31", headers=h)).json()
    assert r["order_count"] == 150
    assert r["total_revenue"] == 15000
    assert r["paid_at_sale"] == 50 * 100 + 50 * 40  # cash in full, credit nothing, partial what was paid
    assert r["gross_profit"] == 15000 - 150 * 80
