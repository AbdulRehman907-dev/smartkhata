from typing import Dict, Any, List, Optional
from app.database import get_database
from app.models.schemas import SyncPushPayload, utc_now_iso
from app.services.order_service import create_order, create_return
from app.services.customer_service import record_customer_payment
from app.services.cashbook_service import create_expense
from app.services.employee_service import mark_attendance

async def pull_catalogue_changes(since_timestamp: Optional[str] = None) -> Dict[str, Any]:
    db = get_database()
    query = {}
    if since_timestamp:
        query = {"updated_at": {"$gte": since_timestamp}}

    p_cursor = db["products"].find(query)
    products = await p_cursor.to_list(2000)
    for p in products:
        p["id"] = p["_id"]

    s_cursor = db["suppliers"].find(query)
    suppliers = await s_cursor.to_list(2000)
    for s in suppliers:
        s["id"] = s["_id"]

    c_cursor = db["customers"].find(query)
    customers = await c_cursor.to_list(2000)
    for c in customers:
        c["id"] = c["_id"]

    e_cursor = db["employees"].find(query)
    employees = await e_cursor.to_list(2000)
    for e in employees:
        e["id"] = e["_id"]

    return {
        "products": products,
        "suppliers": suppliers,
        "customers": customers,
        "employees": employees,
        "server_timestamp": utc_now_iso()
    }

async def push_offline_batch(payload: SyncPushPayload, actor: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    results = []

    # 1. Process Offline Orders
    for order_data in payload.orders:
        client_id = order_data.client_id
        try:
            order_res = await create_order(order_data, created_by=(actor or {}).get("_id"))
            dup = bool(order_res.pop("duplicate", False))
            results.append({
                "client_id": client_id,
                "entity_type": "order",
                "status": "duplicate" if dup else "success",
                "message": "Order already synced." if dup else "Order synced successfully.",
                "data": order_res
            })
        except ValueError as ve:
            # Per-item stock shortfall or validation error
            results.append({
                "client_id": client_id,
                "entity_type": "order",
                "status": "failed",
                "message": str(ve),
                "data": None
            })
        except Exception as e:
            results.append({
                "client_id": client_id,
                "entity_type": "order",
                "status": "failed",
                "message": f"Unexpected error: {str(e)}",
                "data": None
            })

    # 2. Process Offline Attendance
    for att_data in payload.attendance:
        try:
            att_res = await mark_attendance(att_data, actor=actor, allow_recent_days=1)
            results.append({
                "client_id": None,
                "entity_type": "attendance",
                "status": "success",
                "message": f"Attendance for {att_data.date} synced.",
                "data": att_res
            })
        except Exception as e:
            results.append({
                "client_id": None,
                "entity_type": "attendance",
                "status": "failed",
                "message": str(e),
                "data": None
            })

    # 3. Khata payments, returns, and expenses recorded offline (owner only, SRS FR-13).
    # Each is applied through the same rules as an online request; a repeated
    # client_id is reported as a duplicate and treated as success.
    is_owner = (actor or {}).get("role", "owner") == "owner"

    async def _apply(kind: str, items: list, fn):
        for item in items:
            cid = getattr(item, "client_id", None)
            if not is_owner:
                results.append({"client_id": cid, "entity_type": kind, "status": "failed",
                                "message": "Only the shop owner can record this.", "data": None})
                continue
            try:
                res = await fn(item)
                dup = bool(res.pop("duplicate", False)) if isinstance(res, dict) else False
                results.append({"client_id": cid, "entity_type": kind,
                                "status": "duplicate" if dup else "success",
                                "message": "Already applied." if dup else f"{kind} synced.", "data": res})
            except Exception as e:
                results.append({"client_id": cid, "entity_type": kind, "status": "failed",
                                "message": str(e), "data": None})

    await _apply("khata_payment", payload.khata_payments, record_customer_payment)
    await _apply("return", payload.returns, lambda r: create_return(r, created_by=(actor or {}).get("_id")))
    # Offline expenses were already checked against the local wallet balance on the phone.
    await _apply("expense", payload.expenses, lambda e: create_expense(e, check_balance=False))

    return {"results": results}
