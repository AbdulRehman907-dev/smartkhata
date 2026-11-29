import pytest  # type: ignore
from datetime import datetime, timedelta, timezone
from httpx import AsyncClient  # type: ignore
from app.database import get_database, set_current_shop, reset_current_shop
from tests.conftest import shop_of

@pytest.mark.asyncio
async def test_scikit_learn_demand_forecasting(client: AsyncClient, owner_headers):
    p_res = await client.post("/api/products", json={
        "name": "Atta 10kg",
        "category": "Flour",
        "unit": "bag",
        "buying_price": 900.0,
        "selling_price": 1100.0,
        "current_stock": 50.0,
        "low_stock_threshold": 10.0
    }, headers=owner_headers)
    prod_id = p_res.json()["id"]

    shop_token = set_current_shop(shop_of(owner_headers))
    db = get_database()
    now_dt = datetime.now(timezone.utc)
    # an established product (the 7-day "new product" rule must not apply)
    await db["products"].update_one({"_id": prod_id}, {"$set": {"created_at": (now_dt - timedelta(days=40)).isoformat()}})

    for day_offset in range(30):
        order_date = (now_dt - timedelta(days=day_offset)).isoformat()
        await db["orders"].insert_one({
            "_id": f"seed_order_{day_offset}",
            "line_items": [
                {
                    "product_id": prod_id,
                    "product_name": "Atta 10kg",
                    "buying_price": 900.0,
                    "unit_price": 1100.0,
                    "quantity": 2.0,
                    "line_total": 2200.0
                }
            ],
            "subtotal": 2200.0,
            "discount": 0.0,
            "total_amount": 2200.0,
            "payment_method": "cash",
            "amount_paid_now": 2200.0,
            "amount_added_to_khata": 0.0,
            "created_at": order_date
        })

    reset_current_shop(shop_token)
    forecast_res = await client.get("/api/forecast", headers=owner_headers)
    assert forecast_res.status_code == 200
    data = forecast_res.json()
    forecasts = data["forecasts"]

    atta_forecast = next((f for f in forecasts if f["product_id"] == prod_id), None)
    assert atta_forecast is not None
    assert atta_forecast["method_used"] == "linear_regression"
    assert atta_forecast["historical_days_with_sales"] == 30

    pred_demand = atta_forecast["predicted_7day_demand"]
    assert 12.5 <= pred_demand <= 15.5
    assert atta_forecast["needs_restock"] is False

    p_b_res = await client.post("/api/products", json={
        "name": "New Spice Pack",
        "category": "Spices",
        "unit": "pack",
        "buying_price": 50.0,
        "selling_price": 80.0,
        "current_stock": 2.0,
        "low_stock_threshold": 5.0
    }, headers=owner_headers)
    prod_b_id = p_b_res.json()["id"]

    forecast_res_2 = await client.get("/api/forecast", headers=owner_headers)
    spice_forecast = next((f for f in forecast_res_2.json()["forecasts"] if f["product_id"] == prod_b_id), None)
    assert spice_forecast is not None
    # Product younger than 7 days: only the low-stock threshold rule applies (SRS UC-08)
    assert spice_forecast["method_used"] == "threshold_rule"
    assert spice_forecast["needs_restock"] is True
    assert spice_forecast["suggested_reorder_qty"] == 3.0  # 0 predicted + 5 threshold - 2 stock


@pytest.mark.asyncio
async def test_forecast_rules_moving_average_and_reorder_formula(client: AsyncClient, owner_headers):
    """SRS FR-11: moving average below 5 sale days; reorder = predicted + threshold - stock; returns net out."""
    from tests.conftest import shop_of
    h = owner_headers
    prod = (await client.post("/api/products", json={
        "name": "Ghee 1kg", "category": "Grocery", "unit": "kg", "buying_price": 400.0,
        "selling_price": 480.0, "current_stock": 12.0, "low_stock_threshold": 5.0}, headers=h)).json()
    old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    shop_token = set_current_shop(shop_of(h))
    db = get_database()
    await db["products"].update_one({"_id": prod["id"]}, {"$set": {"created_at": old}})
    now = datetime.now(timezone.utc)
    # 3 sale days of 7 units each = 21 units in 30 days -> 0.7/day -> 4.9 per week
    for d in (1, 5, 9):
        await db["orders"].insert_one({"_id": f"o{d}", "created_at": (now - timedelta(days=d)).isoformat(),
                                       "line_items": [{"product_id": prod["id"], "quantity": 7.0}], "total_amount": 0})
    # a return of 3 units on one of those days reduces net sales to 18 -> 0.6/day -> 4.2 per week
    await db["returns"].insert_one({"_id": "r1", "created_at": (now - timedelta(days=5)).isoformat(),
                                    "lines": [{"product_id": prod["id"], "quantity": 3.0}]})
    reset_current_shop(shop_token)

    f = next(x for x in (await client.get("/api/forecast", headers=h)).json()["forecasts"] if x["product_id"] == prod["id"])
    assert f["method_used"] == "moving_average"
    assert f["predicted_7day_demand"] == 4.2
    # 12 - 4.2 = 7.8 > threshold 5 -> no restock yet
    assert f["needs_restock"] is False and f["suggested_reorder_qty"] == 0

    await client.post("/api/products/adjust-stock", json={"product_id": prod["id"], "quantity_change": -6, "reason": "count"}, headers=h)
    f = next(x for x in (await client.get("/api/forecast", headers=h)).json()["forecasts"] if x["product_id"] == prod["id"])
    # stock 6: 6 - 4.2 = 1.8 <= 5 -> restock, reorder = ceil(4.2 + 5 - 6) = 4
    assert f["needs_restock"] is True and f["suggested_reorder_qty"] == 4.0
    rec = (await client.get("/api/restock/recommendations", headers=h)).json()
    assert rec["recommendations"][0]["product_id"] == prod["id"]  # most urgent first
