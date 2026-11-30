import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Dict, Any, Tuple
from app.database import get_database, run_transaction
from app.models.schemas import CustomerCreate, CustomerUpdate, CustomerPayment, utc_now_iso

def _format_customer(c: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(c.get("_id", c.get("id", ""))),
        "name": str(c.get("name", "Customer")),
        "phone": str(c.get("phone", "") or ""),
        "address": str(c.get("address", "") or ""),
        "type": str(c.get("type", "regular") or "regular"),
        "balance_due": float(c.get("balance_due", 0.0) or 0.0),
        "credit_limit": float(c.get("credit_limit", 0.0) or 0.0),
        "updated_at": str(c.get("updated_at") or utc_now_iso()),
    }

async def create_customer(data: CustomerCreate) -> Dict[str, Any]:
    db = get_database()
    now = utc_now_iso()
    doc = data.model_dump()
    doc["_id"] = str(uuid.uuid4())
    doc["balance_due"] = float(doc.pop("opening_balance", 0.0) or 0.0)
    doc["updated_at"] = now
    await db["customers"].insert_one(doc)
    return _format_customer(doc)

async def get_customers() -> List[Dict[str, Any]]:
    db = get_database()
    cursor = db["customers"].find({})
    customers = await cursor.to_list(1000)
    return [_format_customer(c) for c in customers]

async def get_customer_by_id(customer_id: str) -> Optional[Dict[str, Any]]:
    db = get_database()
    doc = await db["customers"].find_one({"_id": customer_id})
    if not doc:
        doc = await db["customers"].find_one({"id": customer_id})
    if not doc:
        return None
    return _format_customer(doc)

async def _record_customer_payment_tx(data: CustomerPayment) -> Dict[str, Any]:
    db = get_database()
    now = utc_now_iso()
    customer = await get_customer_by_id(data.customer_id)
    if not customer:
        raise ValueError(f"Customer with ID '{data.customer_id}' not found.")
    
    if data.amount <= 0:
        raise ValueError("Payment amount must be greater than zero.")

    if data.client_id:
        existing = await db["customer_payments"].find_one({"client_id": data.client_id})
        if existing:
            existing["id"] = existing["_id"]
            existing["duplicate"] = True
            existing["new_balance_due"] = customer.get("balance_due", 0.0)
            return existing

    method = (data.payment_method or "cash").lower()
    if method not in ("cash", "jazzcash", "easypaisa", "nayapay", "bank"):
        raise ValueError(f"Unknown wallet '{data.payment_method}'.")

    payment_date = data.date or now
    payment_doc = {
        "_id": str(uuid.uuid4()),
        "client_id": data.client_id,
        "customer_id": data.customer_id,
        "amount": data.amount,
        "payment_method": method,
        "note": data.note or "Khata payment received",
        "date": payment_date,
        # A payment larger than the balance leaves a negative balance = advance (UC-04)
        "advance": max(0.0, data.amount - max(0.0, customer.get("balance_due", 0.0))),
    }
    await db["customer_payments"].insert_one(payment_doc)

    # Reduce balance_due
    new_balance = customer.get("balance_due", 0.0) - data.amount
    await db["customers"].update_one(
        {"_id": data.customer_id},
        {
            "$inc": {"balance_due": -data.amount},
            "$set": {"updated_at": now}
        }
    )

    payment_doc["id"] = payment_doc["_id"]
    payment_doc["new_balance_due"] = new_balance
    return payment_doc

async def get_customer_transaction_history(customer_id: str) -> List[Dict[str, Any]]:
    db = get_database()
    customer = await get_customer_by_id(customer_id)
    if not customer:
        raise ValueError(f"Customer with ID '{customer_id}' not found.")

    history: List[Dict[str, Any]] = []

    # Fetch orders for this customer where amount_added_to_khata > 0
    order_cursor = db["orders"].find({"customer_id": customer_id, "amount_added_to_khata": {"$gt": 0}})
    orders = await order_cursor.to_list(1000)

    for o in orders:
        history.append({
            "type": "sale_credit",
            "id": o["_id"],
            "date": o.get("created_at", ""),
            "amount": o.get("amount_added_to_khata", 0.0),
            "description": f"Credit Sale (Order #{str(o['_id'])[:8]})",
            "payment_method": o.get("payment_method"),
            "total_order_amount": o.get("total_amount")
        })

    # Fetch customer payments
    pay_cursor = db["customer_payments"].find({"customer_id": customer_id})
    payments = await pay_cursor.to_list(1000)

    for p in payments:
        history.append({
            "type": "payment_received",
            "id": p["_id"],
            "date": p.get("date", ""),
            "amount": p.get("amount", 0.0),
            "description": f"Payment: {p.get('note', 'Khata payment')}"
        })

    # Customer returns that reduced the balance
    returns = await db["returns"].find({"customer_id": customer_id}).to_list(1000)
    for r in returns:
        history.append({
            "type": "return",
            "id": r["_id"],
            "date": r.get("created_at", ""),
            "amount": r.get("credit_adjustment", 0.0),
            "refund": r.get("cash_refund", 0.0),
            "description": f"Return (Invoice #{r.get('invoice_no') or str(r.get('order_id', ''))[:8]})"
        })

    # Sort interleaved history newest-first
    history.sort(key=lambda x: x.get("date", ""), reverse=True)
    return history

_PKT = timezone(timedelta(hours=5))  # shops keep Pakistan time; months start at local midnight


def _parse_ts(ts: Any) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _month_bounds(month: str) -> Tuple[datetime, datetime]:
    """'2026-11' -> [1 Nov 00:00 PKT, 1 Dec 00:00 PKT)."""
    try:
        year, mon = (int(x) for x in month.split("-"))
        start = datetime(year, mon, 1, tzinfo=_PKT)
    except (ValueError, TypeError):
        raise ValueError("Month must look like 2026-11.")
    end = datetime(year + (mon == 12), mon % 12 + 1, 1, tzinfo=_PKT)
    return start, end


async def get_customer_statement(customer_id: str, month: str) -> Dict[str, Any]:
    """One customer's khata for a month (UC-04 statement): every purchase with its
    products, payments and returns in date order with a running balance, the opening
    and closing balance, and a per-product summary of what was bought and how much of
    it went on credit."""
    db = get_database()
    customer = await get_customer_by_id(customer_id)
    if not customer:
        raise ValueError(f"Customer with ID '{customer_id}' not found.")
    start, end = _month_bounds(month)

    orders = await db["orders"].find({"customer_id": customer_id}).to_list(5000)
    payments = await db["customer_payments"].find({"customer_id": customer_id}).to_list(5000)
    returns = await db["returns"].find({"customer_id": customer_id}).to_list(5000)

    # Every event with its effect on the balance (+ = customer owes more).
    events: List[Dict[str, Any]] = []
    for o in orders:
        khata = float(o.get("amount_added_to_khata", 0.0) or 0.0)
        total = float(o.get("total_amount", 0.0) or 0.0)
        events.append({
            "kind": "sale", "at": _parse_ts(o.get("created_at")), "change": khata, "doc": o,
            "entry": {
                "type": "sale",
                "date": o.get("created_at", ""),
                "reference": f"Invoice #{o['invoice_no']}" if o.get("invoice_no") else f"#{str(o['_id'])[:8]}",
                "items": [
                    {"product_name": li.get("product_name", "Item"), "quantity": float(li.get("quantity", 0) or 0),
                     "unit_price": float(li.get("unit_price", 0) or 0), "line_total": float(li.get("line_total", 0) or 0)}
                    for li in o.get("line_items", [])
                ],
                "total": total,
                "paid_now": float(o.get("amount_paid_now", 0.0) or 0.0),
                "debit": khata,
                "credit": 0.0,
            },
        })
    for p in payments:
        amount = float(p.get("amount", 0.0) or 0.0)
        events.append({
            "kind": "payment", "at": _parse_ts(p.get("date")), "change": -amount,
            "entry": {"type": "payment", "date": p.get("date", ""),
                      "reference": (p.get("payment_method") or "cash").title(),
                      "note": p.get("note", ""), "debit": 0.0, "credit": amount},
        })
    for r in returns:
        credit = float(r.get("credit_adjustment", 0.0) or 0.0)
        events.append({
            "kind": "return", "at": _parse_ts(r.get("created_at")), "change": -credit,
            "entry": {"type": "return", "date": r.get("created_at", ""),
                      "reference": f"Return (Invoice #{r.get('invoice_no')})" if r.get("invoice_no") else "Return",
                      "cash_refund": float(r.get("cash_refund", 0.0) or 0.0), "debit": 0.0, "credit": credit},
        })

    # Opening balance = today's balance minus everything recorded since the month began
    # (this also covers the opening balance typed in when the customer was added).
    after_start = sum(e["change"] for e in events if e["at"] is None or e["at"] >= start)
    opening = round(float(customer.get("balance_due", 0.0)) - after_start, 2)

    in_month = sorted((e for e in events if e["at"] is not None and start <= e["at"] < end), key=lambda e: e["at"])
    running = opening
    entries, products = [], {}
    totals = {"purchases": 0.0, "paid_at_sale": 0.0, "debit": 0.0, "credit": 0.0, "payments": 0.0, "returns": 0.0}
    for e in in_month:
        running = round(running + e["change"], 2)
        entry = dict(e["entry"], balance=running)
        entries.append(entry)
        totals["debit"] += entry["debit"]
        totals["credit"] += entry["credit"]
        if e["kind"] == "sale":
            totals["purchases"] += entry["total"]
            totals["paid_at_sale"] += entry["paid_now"]
            subtotal = sum(i["line_total"] for i in entry["items"]) or 1.0
            credit_share = entry["debit"] / subtotal  # discount and part-payment spread over the lines
            for item in entry["items"]:
                row = products.setdefault(item["product_name"], {"product_name": item["product_name"],
                                                                 "quantity": 0.0, "amount": 0.0, "on_credit": 0.0})
                row["quantity"] += item["quantity"]
                row["amount"] += item["line_total"]
                row["on_credit"] += item["line_total"] * credit_share
        elif e["kind"] == "payment":
            totals["payments"] += entry["credit"]
        else:
            totals["returns"] += entry["credit"]

    product_rows = sorted(products.values(), key=lambda r: -r["amount"])
    for row in product_rows:
        row["quantity"] = round(row["quantity"], 3)
        row["amount"] = round(row["amount"], 2)
        row["on_credit"] = round(row["on_credit"], 2)
        row["paid"] = round(row["amount"] - row["on_credit"], 2)

    return {
        "customer": {"id": customer["id"], "name": customer["name"], "phone": customer["phone"]},
        "month": f"{start:%Y-%m}",
        "month_label": f"{start:%B %Y}",
        "opening_balance": opening,
        "closing_balance": running,
        "totals": {k: round(v, 2) for k, v in totals.items()},
        "entries": entries,
        "products": product_rows,
    }


async def update_customer(customer_id: str, updates: CustomerUpdate) -> Optional[Dict[str, Any]]:
    db = get_database()
    update_data = {k: v for k, v in updates.model_dump().items() if v is not None}
    if not update_data:
        return await get_customer_by_id(customer_id)
    
    update_data["updated_at"] = utc_now_iso()
    res = await db["customers"].update_one({"_id": customer_id}, {"$set": update_data})
    if res.matched_count == 0:
        return None
    return await get_customer_by_id(customer_id)

async def delete_customer(customer_id: str) -> bool:
    db = get_database()
    res = await db["customers"].delete_one({"_id": customer_id})
    return res.deleted_count > 0

async def record_customer_payment(*args, **kwargs) -> Dict[str, Any]:
    """Khata payment: ledger entry and balance together. Runs as one database transaction."""
    return await run_transaction(_record_customer_payment_tx, *args, **kwargs)
