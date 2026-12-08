"""Smart Restock demand forecast (SRS FR-11, UC-08; SDD 6.6).

For each product, daily NET sales (sales minus customer returns) over the last
30 days are used to predict the next 7 days:

  * product younger than 7 days  -> threshold rule only (too new to forecast)
  * fewer than 5 days with sales -> moving average of daily net sales x 7
  * otherwise                    -> scikit-learn Linear Regression on the series

A product is on the restock list when  stock - predicted demand <= threshold,
with  reorder = ceil(predicted + threshold - stock), never below 0.
The list is ordered by days of stock left. Forecasts are advisory only.
"""
import math
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Any, Optional

import numpy as np
from sklearn.linear_model import LinearRegression

from app.database import get_database
from app.models.schemas import utc_now_iso
from app.services.inventory_service import get_products

WINDOW_DAYS = 30
HORIZON_DAYS = 7
MIN_SALE_DAYS_FOR_REGRESSION = 5
MIN_PRODUCT_AGE_DAYS = 7


def _parse(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


async def generate_demand_forecast() -> Dict[str, Any]:
    db = get_database()
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=WINDOW_DAYS)).isoformat()

    products = await get_products()
    daily = {p["id"]: [0.0] * WINDOW_DAYS for p in products}

    def add(ts, lines, sign):
        dt = _parse(ts)
        if not dt:
            return
        diff = (now.date() - dt.date()).days
        if 0 <= diff < WINDOW_DAYS:
            idx = WINDOW_DAYS - 1 - diff  # 0 = oldest day, 29 = today
            for line in lines or []:  # an older record can hold null for its lines or a quantity
                pid = line.get("product_id")
                if pid in daily:
                    daily[pid][idx] += sign * float(line.get("quantity") or 0.0)

    for o in await db["orders"].find({"created_at": {"$gte": since}}).to_list(20000):
        add(o.get("created_at"), o.get("line_items", []), +1)
    for r in await db["returns"].find({"created_at": {"$gte": since}}).to_list(20000):
        add(r.get("created_at"), r.get("lines", []), -1)

    items: List[Dict[str, Any]] = []
    for p in products:
        pid = p["id"]
        stock = float(p.get("current_stock", 0.0))
        threshold = float(p.get("low_stock_threshold", 5.0))
        created = _parse(p.get("created_at"))
        age_days = (now.date() - created.date()).days if created else WINDOW_DAYS

        window = max(1, min(WINDOW_DAYS, age_days + 1))
        series = [max(0.0, q) for q in daily[pid][-window:]]
        sale_days = sum(1 for q in series if q > 0)
        avg_daily = sum(series) / window

        if age_days < MIN_PRODUCT_AGE_DAYS:
            method = "threshold_rule"
            predicted = avg_daily * HORIZON_DAYS
            needs = stock <= threshold
        else:
            if sale_days >= MIN_SALE_DAYS_FOR_REGRESSION:
                method = "linear_regression"
                X = np.arange(window).reshape(-1, 1)
                model = LinearRegression().fit(X, np.array(series))
                future = model.predict(np.arange(window, window + HORIZON_DAYS).reshape(-1, 1))
                predicted = float(np.clip(future, 0, None).sum())
            else:
                method = "moving_average"
                predicted = avg_daily * HORIZON_DAYS
            needs = (stock - predicted) <= threshold

        # A flagged product always gets something to order (at the boundary the formula gives 0)
        reorder = max(1, math.ceil(predicted + threshold - stock)) if needs else 0
        per_day = predicted / HORIZON_DAYS
        days_left = round(stock / per_day, 1) if per_day > 0 else None

        items.append({
            "product_id": pid,
            "product_name": p["name"],
            "unit": p.get("unit", ""),
            "current_stock": stock,
            "low_stock_threshold": threshold,
            "historical_days_with_sales": sale_days,
            "avg_daily_sales": round(avg_daily, 2),
            "predicted_7day_demand": round(predicted, 2),
            "days_of_stock_left": days_left,
            "needs_restock": bool(needs),
            "suggested_reorder_qty": float(reorder),
            "method_used": method,
        })

    # Most urgent first: products needing restock, then by days of stock left
    items.sort(key=lambda i: (not i["needs_restock"],
                              i["days_of_stock_left"] if i["days_of_stock_left"] is not None else (0 if i["current_stock"] <= i["low_stock_threshold"] else 1e9)))
    return {"forecasts": items, "generated_at": utc_now_iso()}
