import uuid
from typing import List, Optional, Dict, Any
from app.database import get_database, get_raw_database, get_current_shop, run_transaction
from app.models.schemas import OrderCreate, ReturnCreate, utc_now_iso
from app.services.inventory_service import get_product_by_id, adjust_stock
from app.services.customer_service import get_customer_by_id

WALLETS = ["cash", "jazzcash", "easypaisa", "nayapay", "bank"]
# What older apps send as the name of a customer who is not in the customer list.
_WALK_IN_LABELS = {"", "walk-in customer", "walk-in", "walk in", "walkin"}


def walk_in_name(name: Optional[str]) -> Optional[str]:
    """The name typed or said for a one-time customer, tidied; None when no real name was given."""
    tidy = " ".join((name or "").split())[:80]
    return None if tidy.lower() in _WALK_IN_LABELS else tidy


async def _next_invoice_no() -> int:
    """Sequential invoice number per shop (SDD Table 5.6)."""
    shop_id = get_current_shop()
    raw = get_raw_database()
    if shop_id and await raw["shops"].find_one({"_id": shop_id}):
        await raw["shops"].update_one({"_id": shop_id}, {"$inc": {"next_invoice_no": 1}})
        shop = await raw["shops"].find_one({"_id": shop_id})
        return int(shop.get("next_invoice_no", 2)) - 1
    return await get_database()["orders"].count_documents({}) + 1


async def _create_order_tx(order_data: OrderCreate, created_by: Optional[str] = None, allow_over_limit: bool = False) -> Dict[str, Any]:
    db = get_database()
    now = utc_now_iso()

    # 1. Idempotency Check (if client_id is provided)
    if order_data.client_id:
        existing = await db["orders"].find_one({"client_id": order_data.client_id})
        if existing:
            existing["id"] = existing["_id"]
            existing["duplicate"] = True
            return existing

    # 2. Validate Customer Requirement
    customer = None
    if order_data.payment_method in ["credit", "partial"]:
        if not order_data.customer_id:
            raise ValueError(
                f"A customer is required for {order_data.payment_method} orders. A walk-in (one-time) customer pays "
                f"the whole bill now; add them as a customer to put it on a khata.")
        customer = await get_customer_by_id(order_data.customer_id)
        if not customer:
            raise ValueError(f"Customer with ID '{order_data.customer_id}' not found.")
    elif order_data.customer_id:
        customer = await get_customer_by_id(order_data.customer_id)

    # 3. Product Lookup & Stock Pre-Validation Phase across ALL line items
    validated_lines = []
    subtotal = 0.0

    for item in order_data.line_items:
        prod = await get_product_by_id(item.product_id)
        if not prod:
            raise ValueError(f"Product with ID '{item.product_id}' not found.")
        
        req_qty = item.quantity
        curr_stock = prod.get("current_stock", 0.0)

        # STRICT CHECK: Reject whole order if stock is insufficient
        if curr_stock < req_qty:
            shortfall = req_qty - curr_stock
            raise ValueError(
                f"Insufficient stock for product '{prod['name']}'. Requested: {req_qty}, Available: {curr_stock}. Shortfall: {shortfall}."
            )
        
        unit_price = prod.get("selling_price") or prod.get("sale_price") or 0.0
        line_total = req_qty * unit_price
        subtotal += line_total

        validated_lines.append({
            "product_id": item.product_id,
            "product_name": prod["name"],
            "category": prod.get("category", ""),
            "buying_price": prod.get("buying_price", 0.0),
            "unit_price": unit_price,
            "quantity": req_qty,
            "line_total": line_total
        })

    # 4. Total and Payment Validation
    total_amount = max(0.0, subtotal - order_data.discount)
    payment_method = order_data.payment_method.lower()

    if payment_method == "cash":
        amount_paid_now = total_amount
        amount_added_to_khata = 0.0
    elif payment_method == "credit":
        amount_paid_now = 0.0
        amount_added_to_khata = total_amount
    elif payment_method == "partial":
        amount_paid_now = order_data.amount_paid_now
        if amount_paid_now <= 0 or amount_paid_now > total_amount:
            raise ValueError("For a partial payment the amount paid must be more than 0 and not more than the total.")
        amount_added_to_khata = total_amount - amount_paid_now
    elif payment_method in WALLETS:
        # Paid in full through a specific wallet (JazzCash, EasyPaisa, bank...)
        amount_paid_now = total_amount
        amount_added_to_khata = 0.0
    else:
        raise ValueError(f"Invalid payment method '{order_data.payment_method}'. Must be cash, credit, or partial.")

    if order_data.discount < 0 or order_data.discount > subtotal:
        raise ValueError("Discount must be between 0 and the order subtotal.")

    # Credit limit (SRS UC-03): only the owner may exceed it.
    if amount_added_to_khata > 0 and customer and customer.get("credit_limit"):
        new_balance = float(customer.get("balance_due", 0.0)) + amount_added_to_khata
        if new_balance > float(customer["credit_limit"]) and not allow_over_limit:
            raise ValueError(
                f"Credit limit exceeded for {customer['name']} (limit Rs. {customer['credit_limit']:.0f}). Only the owner can override."
            )

    wallet = (order_data.wallet or (payment_method if payment_method in WALLETS else "cash")).lower()
    if wallet not in WALLETS:
        wallet = "cash"

    # 5. Stock Deduction Phase (only AFTER all lines pass validation)
    for line in validated_lines:
        await adjust_stock(
            product_id=str(line["product_id"]),
            quantity_change=-float(line["quantity"]),
            reason="Sale order deduction"
        )

    # 6. Update Customer Khata Balance (if credit/partial)
    if amount_added_to_khata > 0 and customer:
        await db["customers"].update_one(
            {"_id": customer["id"]},
            {
                "$inc": {"balance_due": amount_added_to_khata},
                "$set": {"updated_at": now}
            }
        )

    # 7. Construct and Save Order Record
    order_id = str(uuid.uuid4())
    order_doc = {
        "_id": order_id,
        "line_items": validated_lines,
        "subtotal": subtotal,
        "discount": order_data.discount,
        "total_amount": total_amount,
        "payment_method": payment_method,
        "amount_paid_now": amount_paid_now,
        "amount_added_to_khata": amount_added_to_khata,
        "customer_id": order_data.customer_id,
        "customer_name": customer["name"] if customer else walk_in_name(order_data.customer_name),
        "created_at": now,
        "created_by": created_by,
        "client_id": order_data.client_id,
        "invoice_no": await _next_invoice_no(),
        "wallet": wallet,
        "total_returned": 0.0,
    }
    await db["orders"].insert_one(order_doc)
    order_doc["id"] = order_id
    return order_doc

async def get_orders(limit: int = 100, created_by: Optional[str] = None) -> List[Dict[str, Any]]:
    db = get_database()
    cursor = db["orders"].find({"created_by": created_by} if created_by else {}).sort("created_at", -1).limit(limit)
    orders = await cursor.to_list(limit)
    for o in orders:
        o["id"] = o["_id"]
    return orders

async def get_order_by_id(order_id: str) -> Optional[Dict[str, Any]]:
    db = get_database()
    doc = await db["orders"].find_one({"_id": order_id})
    if doc:
        doc["id"] = doc["_id"]
    return doc


async def _create_return_tx(data: ReturnCreate, created_by: Optional[str] = None) -> Dict[str, Any]:
    """Customer return against an earlier sale (SRS UC-04, FR-03).

    Restores stock, reduces the customer's khata by the returned value (after the
    order's discount share), and refunds any remainder from the chosen wallet.
    The same client_id is never applied twice.
    """
    from app.services.customer_service import get_customer_by_id
    db = get_database()
    if data.client_id:
        existing = await db["returns"].find_one({"client_id": data.client_id})
        if existing:
            existing["id"] = existing["_id"]
            existing["duplicate"] = True
            return existing

    order = await db["orders"].find_one({"_id": data.order_id})
    if not order:
        raise LookupError("Order not found.")
    if not data.lines:
        raise ValueError("Select at least one item to return.")
    wallet = (data.refund_wallet or "cash").lower()
    if wallet not in WALLETS:
        raise ValueError(f"Unknown wallet '{data.refund_wallet}'.")

    line_items = [dict(l) for l in order.get("line_items", [])]
    subtotal = float(order.get("subtotal") or sum(l.get("line_total", 0.0) for l in line_items))
    discount_factor = (1.0 - float(order.get("discount", 0.0)) / subtotal) if subtotal > 0 else 1.0

    # Validate every line before changing anything
    planned = []
    for rl in data.lines:
        if rl.quantity <= 0:
            raise ValueError("Return quantity must be greater than zero.")
        line = next((l for l in line_items if l.get("product_id") == rl.product_id), None)
        if not line:
            raise ValueError(f"Product '{rl.product_id}' is not on this order.")
        returnable = float(line.get("quantity", 0.0)) - float(line.get("returned_quantity", 0.0))
        if rl.quantity > returnable + 1e-9:
            raise ValueError(f"Only {returnable:g} of {line.get('product_name', 'this item')} can still be returned.")
        planned.append((line, rl.quantity))

    total_value = 0.0
    lines_out = []
    for line, qty in planned:
        value = round(qty * float(line.get("unit_price", 0.0)) * discount_factor, 2)
        total_value += value
        line["returned_quantity"] = float(line.get("returned_quantity", 0.0)) + qty
        lines_out.append({
            "product_id": line["product_id"], "product_name": line.get("product_name"),
            "quantity": qty, "unit_price": line.get("unit_price", 0.0),
            "buying_price": line.get("buying_price", 0.0), "value": value,
        })
    total_value = round(total_value, 2)

    customer = await get_customer_by_id(order["customer_id"]) if order.get("customer_id") else None
    credit = round(min(total_value, max(0.0, float(customer.get("balance_due", 0.0)))), 2) if customer else 0.0
    refund = round(total_value - credit, 2)

    for line, qty in planned:
        await adjust_stock(product_id=str(line["product_id"]), quantity_change=float(qty), reason="Customer return")
    await db["orders"].update_one(
        {"_id": order["_id"]},
        {"$set": {"line_items": line_items}, "$inc": {"total_returned": total_value}},
    )
    if credit > 0:
        await db["customers"].update_one(
            {"_id": customer["id"]},
            {"$inc": {"balance_due": -credit}, "$set": {"updated_at": utc_now_iso()}},
        )

    doc = {
        "_id": str(uuid.uuid4()),
        "client_id": data.client_id,
        "order_id": order["_id"],
        "invoice_no": order.get("invoice_no"),
        "customer_id": order.get("customer_id"),
        "lines": lines_out,
        "total_value": total_value,
        "credit_adjustment": credit,
        "cash_refund": refund,
        "wallet": wallet,
        "note": data.note,
        "created_by": created_by,
        "created_at": utc_now_iso(),
    }
    await db["returns"].insert_one(doc)
    doc["id"] = doc["_id"]
    return doc


async def get_returns(order_id: Optional[str] = None) -> List[Dict[str, Any]]:
    db = get_database()
    docs = await db["returns"].find({"order_id": order_id} if order_id else {}).sort("created_at", -1).to_list(1000)
    for d in docs:
        d["id"] = d["_id"]
    return docs

async def create_order(*args, **kwargs) -> Dict[str, Any]:
    """Sale: stock, khata, invoice number, and order record together. Runs as one database transaction."""
    return await run_transaction(_create_order_tx, *args, **kwargs)

async def create_return(*args, **kwargs) -> Dict[str, Any]:
    """Customer return: stock, order lines, khata, and refund together. Runs as one database transaction."""
    return await run_transaction(_create_return_tx, *args, **kwargs)
