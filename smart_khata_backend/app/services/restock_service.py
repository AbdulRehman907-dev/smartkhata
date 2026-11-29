from typing import Dict, Any
from app.services.forecast_service import generate_demand_forecast


async def calculate_smart_restock_recommendations(lead_time_days: int = 3, **_ignored) -> Dict[str, Any]:
    """Restock list (SRS UC-08): the products the forecast flags, most urgent first.

    Uses the same forecast and reorder rule as /api/forecast:
    reorder = ceil(predicted 7-day demand + low-stock threshold - stock).
    `lead_time_days` is reported so the owner can see which items will run out
    before a new delivery could arrive.
    """
    forecast = await generate_demand_forecast()
    recs = []
    for f in forecast["forecasts"]:
        days_left = f.get("days_of_stock_left")
        if f["current_stock"] <= 0:
            priority = "HIGH"
        elif f["needs_restock"] and days_left is not None and days_left <= lead_time_days:
            priority = "HIGH"
        elif f["needs_restock"]:
            priority = "MEDIUM"
        else:
            priority = "LOW"
        recs.append({
            "product_id": f["product_id"],
            "product_name": f["product_name"],
            "unit": f.get("unit", ""),
            "current_stock": f["current_stock"],
            "low_stock_threshold": f["low_stock_threshold"],
            "projected_demand_7d": f["predicted_7day_demand"],
            "daily_sales_velocity": round(f["predicted_7day_demand"] / 7.0, 2),
            "days_of_stock_left": days_left,
            "needs_restock": f["needs_restock"],
            "suggested_reorder_qty": f["suggested_reorder_qty"],
            "method_used": f["method_used"],
            "priority": priority,
        })
    return {
        "lead_time_days": lead_time_days,
        "total_products_checked": len(recs),
        "items_needing_restock": sum(1 for r in recs if r["needs_restock"]),
        "recommendations": recs,
        "generated_at": forecast["generated_at"],
    }
