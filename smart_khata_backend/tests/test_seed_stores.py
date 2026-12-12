"""The demo store seed (scripts/seed_stores.py) builds stores that follow the SRS: one shop per account, its own
products, customers of every type, dated history, payroll and stock that never goes below zero."""
import datetime as dt
import os
import sys

import pytest
from httpx import AsyncClient, ASGITransport

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import seed_stores  # noqa: E402


@pytest.mark.asyncio
async def test_two_seeded_stores_are_separate_dated_and_consistent():
    specs = [s for s in seed_stores.STORES if s["key"] in ("alrehman", "pakzarai")]  # one kiryana, one agri
    today = dt.date(2026, 12, 3)
    shops = await seed_stores.build(days=33, today=today, stores=specs)  # starts 31 Oct: November is a whole month
    assert dt.datetime is seed_stores._REAL_DT and dt.date is seed_stores._REAL_DATE  # the real clock is back

    data = seed_stores.records(shops)
    ids = {s.shop_id for s in shops}
    assert len(ids) == 2 and all(d.get("shop_id") in ids for k, v in data.items() if k != "shops" for d in v)
    assert all(d.get("seed") == seed_stores.SEED_TAG for d in data["shops"])
    days = sorted({o["created_at"][:10] for o in data["orders"]})
    assert days[0] == "2026-11-01" and days[-1] == "2026-12-03", (days[0], days[-1])

    from app.main import app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        for shop in shops:
            products = (await c.get("/api/products", headers=shop.h)).json()
            assert {p["id"] for p in products} == {p["id"] for p in shop.products}  # only its own products
            assert all(p["urdu_name"] and p["current_stock"] >= 0 and p["supplier_id"] for p in products)
            kinds = {c["type"] for c in (await c.get("/api/customers", headers=shop.h)).json()}
            assert {"regular", "farmer"} <= kinds
            runs = (await c.get("/api/payroll", headers=shop.h)).json()
            assert [(r["month"], r["status"]) for r in runs] == [("2026-11", "paid")]
            rec = (await c.get("/api/restock/recommendations", headers=shop.h)).json()
            assert rec["total_products_checked"] == len(products)
    assert all(s.skipped <= 3 for s in shops)
