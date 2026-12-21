import uuid
from typing import List, Optional, Dict, Any
from app.database import get_database, run_transaction
from app.models.schemas import ProductCreate, ProductUpdate, SupplierCreate, clean_aliases, utc_now_iso
from app.services.cashbook_service import WALLETS

async def create_product(data: ProductCreate) -> Dict[str, Any]:
    db = get_database()
    now = utc_now_iso()
    doc = data.model_dump()
    doc["_id"] = str(uuid.uuid4())
    doc["created_at"] = now  # used by the forecast's "younger than 7 days" rule
    doc["updated_at"] = now
    await db["products"].insert_one(doc)
    doc["id"] = doc["_id"]
    return doc

def _format_product(p: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(p.get("_id", p.get("id", ""))),
        "created_at": p.get("created_at"),
        "name": str(p.get("name", "Product")),
        "urdu_name": str(p.get("urdu_name", "") or ""),
        "category": str(p.get("category", "General") or "General"),
        "unit": str(p.get("unit", "kg") or "kg"),
        "buying_price": float(p.get("buying_price", p.get("cost_price", 0.0)) or 0.0),
        "selling_price": float(p.get("selling_price", p.get("sale_price", 0.0)) or 0.0),
        "current_stock": float(p.get("current_stock", 0.0) or 0.0),
        "low_stock_threshold": float(p.get("low_stock_threshold", p.get("min_stock_alert", 5.0)) or 5.0),
        "supplier_id": p.get("supplier_id"),
        "barcode": p.get("barcode"),
        "updated_at": str(p.get("updated_at") or utc_now_iso()),
        "aliases": [str(a) for a in (p.get("aliases") or []) if a],
    }

async def get_products(
    search: Optional[str] = None,
    category: Optional[str] = None,
    low_stock_only: bool = False
) -> List[Dict[str, Any]]:
    db = get_database()
    query: Dict[str, Any] = {}

    if category:
        query["category"] = category

    if search:
        query["$or"] = [
            {"name": {"$regex": search, "$options": "i"}},
            {"urdu_name": {"$regex": search, "$options": "i"}}
        ]

    cursor = db["products"].find(query)
    products = await cursor.to_list(1000)
    formatted = [_format_product(p) for p in products]

    if low_stock_only:
        formatted = [p for p in formatted if p["current_stock"] <= p["low_stock_threshold"]]

    return formatted

async def get_product_by_id(product_id: str) -> Optional[Dict[str, Any]]:
    db = get_database()
    doc = await db["products"].find_one({"_id": product_id})
    if not doc:
        doc = await db["products"].find_one({"id": product_id})
    if doc:
        return _format_product(doc)
    return None

async def update_product(product_id: str, updates: ProductUpdate) -> Optional[Dict[str, Any]]:
    db = get_database()
    update_data = {k: v for k, v in updates.model_dump().items() if v is not None}
    if not update_data:
        return await get_product_by_id(product_id)

    update_data["updated_at"] = utc_now_iso()
    res = await db["products"].update_one({"_id": product_id}, {"$set": update_data})
    if res.matched_count == 0:
        return None
    return await get_product_by_id(product_id)

async def add_product_alias(product_id: str, alias: str) -> Optional[Dict[str, Any]]:
    """Adds one other name for a product (voice: the shopkeeper picked what a spoken word meant). A name another
    product of the shop already has is moved to this product, so each name means one product."""
    db = get_database()
    product = await db["products"].find_one({"_id": product_id})
    if not product:
        return None
    alias = clean_aliases([alias])[0] if clean_aliases([alias]) else ""
    if not alias:
        return _format_product(product)
    others = await db["products"].find({}).to_list(length=None)
    for o in others:
        if o["_id"] != product_id and any(a.lower() == alias.lower() for a in (o.get("aliases") or [])):
            kept = [a for a in o.get("aliases") or [] if a.lower() != alias.lower()]
            await db["products"].update_one({"_id": o["_id"]}, {"$set": {"aliases": kept, "updated_at": utc_now_iso()}})
    names = clean_aliases(list(product.get("aliases") or []) + [alias])
    await db["products"].update_one({"_id": product_id}, {"$set": {"aliases": names, "updated_at": utc_now_iso()}})
    return await get_product_by_id(product_id)


def _average_cost(old_stock: float, old_cost: float, added_qty: float, new_cost: float) -> float:
    """Buying price after adding stock: the average of the stock on hand and the new stock, weighted by quantity
    (the owner's rule, 7 Dec 2026). Stock below zero counts as none; with no stock or no known cost the new cost stands."""
    old_stock = max(0.0, old_stock)
    if old_stock <= 0 or old_cost <= 0:
        return round(new_cost, 2)
    return round((old_stock * old_cost + added_qty * new_cost) / (old_stock + added_qty), 2)


async def _adjust_stock_tx(product_id: str, quantity_change: float, reason: str,
                           buying_price: Optional[float] = None, selling_price: Optional[float] = None,
                           paid_from: Optional[str] = None) -> Dict[str, Any]:
    db = get_database()
    prod = await get_product_by_id(product_id)
    if not prod:
        raise ValueError(f"Product with ID '{product_id}' not found.")

    wallet = (paid_from or "").strip().lower()
    if wallet in ("", "not_paid"):
        wallet = ""
    elif wallet not in WALLETS:
        raise ValueError(f"Unknown wallet '{paid_from}'. Use one of: {', '.join(WALLETS)}, or not_paid.")
    if quantity_change <= 0 and (buying_price is not None or selling_price is not None or wallet):
        raise ValueError("A buying price, a selling price or a wallet is only given when adding stock.")
    for label, price in (("Buying", buying_price), ("Selling", selling_price)):
        if price is not None and price < 0:
            raise ValueError(f"{label} price cannot be negative.")

    new_stock = prod.get("current_stock", 0.0) + quantity_change
    if new_stock < 0:
        raise ValueError(f"Stock cannot be negative. Current: {prod['current_stock']}, adjustment: {quantity_change}")

    now = utc_now_iso()
    # Conditional update: a decrease only applies while enough stock remains, so
    # two devices selling the last items at the same time can never drive stock
    # below zero (SRS UC-02/UC-03 business rule).
    query = {"_id": prod["id"]}  # the real _id, even when called with a legacy "id" such as "prod-004"
    if quantity_change < 0:
        query["current_stock"] = {"$gte": -quantity_change}
    changes: Dict[str, Any] = {"updated_at": now}
    if buying_price is not None:
        changes["buying_price"] = _average_cost(prod.get("current_stock", 0.0), prod.get("buying_price", 0.0),
                                                quantity_change, buying_price)
    if selling_price is not None:
        changes["selling_price"] = round(selling_price, 2)
    res = await db["products"].update_one(query, {"$inc": {"current_stock": quantity_change}, "$set": changes})
    if getattr(res, "matched_count", 1) == 0:
        raise ValueError(f"Insufficient stock for product '{prod.get('name', product_id)}'.")
    if wallet:
        # The money paid is a stock purchase in the Cash Book. The category is left out of profit, because the
        # cost counts when the goods are sold. No balance check, the same as a supplier delivery.
        unit_cost = buying_price if buying_price is not None else prod.get("buying_price", 0.0)
        amount = round(quantity_change * unit_cost, 2)
        if amount > 0:
            await db["expenses"].insert_one({
                "_id": str(uuid.uuid4()),
                "category": "purchases",
                "amount": amount,
                "payment_method": wallet,
                "source_type": "stock_purchase",
                "source_id": prod["id"],
                "note": f"Stock bought: {quantity_change:g} {prod.get('unit', '')} {prod.get('name', '')}",
                "date": now,
            })
    # Log stock adjustment record
    await db["stock_adjustments"].insert_one({
        "_id": str(uuid.uuid4()),
        "product_id": product_id,
        "quantity_change": quantity_change,
        "new_stock": new_stock,
        "reason": reason,
        "timestamp": now
    })

    prod["current_stock"] = new_stock
    prod.update(changes)
    return prod

# Supplier Service Functions
async def create_supplier(data: SupplierCreate) -> Dict[str, Any]:
    db = get_database()
    now = utc_now_iso()
    doc = data.model_dump()
    doc["_id"] = str(uuid.uuid4())
    doc["total_purchased"] = 0.0
    doc["total_paid"] = 0.0
    doc["balance_owed"] = 0.0
    doc["updated_at"] = now
    await db["suppliers"].insert_one(doc)
    doc["id"] = doc["_id"]
    return doc

async def get_suppliers() -> List[Dict[str, Any]]:
    db = get_database()
    cursor = db["suppliers"].find({})
    suppliers = await cursor.to_list(1000)
    for s in suppliers:
        s["id"] = s["_id"]
    return suppliers

async def get_supplier_by_id(supplier_id: str) -> Optional[Dict[str, Any]]:
    db = get_database()
    doc = await db["suppliers"].find_one({"_id": supplier_id})
    if doc:
        doc["id"] = doc["_id"]
    return doc

async def _create_purchase_order_tx(po_data) -> Dict[str, Any]:
    db = get_database()
    now = utc_now_iso()
    supplier = await get_supplier_by_id(po_data.supplier_id)
    if not supplier:
        raise ValueError(f"Supplier with ID '{po_data.supplier_id}' not found.")

    total_cost = 0.0
    processed_items = []

    if not po_data.line_items:
        raise ValueError("A purchase needs at least one item.")
    for item in po_data.line_items:
        if item.quantity <= 0 or item.unit_cost < 0:
            raise ValueError("Quantity must be greater than 0 and cost cannot be negative.")
    total_preview = sum(i.quantity * i.unit_cost for i in po_data.line_items)
    if po_data.amount_paid_now < 0 or po_data.amount_paid_now > total_preview:
        raise ValueError("Amount paid must be between 0 and the purchase total.")

    for item in po_data.line_items:
        prod = await get_product_by_id(item.product_id)
        if not prod:
            raise ValueError(f"Product ID '{item.product_id}' not found.")
        line_cost = item.quantity * item.unit_cost
        total_cost += line_cost

        # Increase stock and record the latest buying price (SDD 6.2). Only Add Stock averages the price: the owner
        # kept the newest price for deliveries (8 Dec 2026).
        await adjust_stock(item.product_id, item.quantity, reason=f"Purchase order from {supplier['name']}")
        await db["products"].update_one({"_id": prod["id"]}, {"$set": {"buying_price": item.unit_cost}})
        processed_items.append({
            "product_id": item.product_id,
            "product_name": prod["name"],
            "quantity": item.quantity,
            "unit_cost": item.unit_cost,
            "line_cost": line_cost
        })

    amount_paid = po_data.amount_paid_now
    balance_increase = total_cost - amount_paid

    # Update supplier running totals
    await db["suppliers"].update_one(
        {"_id": po_data.supplier_id},
        {
            "$inc": {
                "total_purchased": total_cost,
                "total_paid": amount_paid,
                "balance_owed": balance_increase
            },
            "$set": {"updated_at": now}
        }
    )

    # If immediate payment made, log cashbook expense
    if amount_paid > 0:
        await db["expenses"].insert_one({
            "_id": str(uuid.uuid4()),
            "category": "supplier_payment",
            "amount": amount_paid,
            "payment_method": (getattr(po_data, "wallet", None) or "cash").lower(),
            "source_type": "purchase",
            "note": f"Immediate payment for PO to supplier '{supplier['name']}'",
            "date": now
        })

    po_doc = {
        "_id": str(uuid.uuid4()),
        "supplier_id": po_data.supplier_id,
        "supplier_name": supplier["name"],
        "line_items": processed_items,
        "total_cost": total_cost,
        "amount_paid_now": amount_paid,
        "balance_added": balance_increase,
        "date": po_data.date or now
    }
    await db["purchase_orders"].insert_one(po_doc)
    po_doc["id"] = po_doc["_id"]
    return po_doc

async def delete_product(product_id: str) -> bool:
    db = get_database()
    res = await db["products"].delete_one({"_id": product_id})
    return res.deleted_count > 0

async def adjust_stock(*args, **kwargs) -> Dict[str, Any]:
    """Changes stock and logs the adjustment. Runs as one database transaction."""
    return await run_transaction(_adjust_stock_tx, *args, **kwargs)

async def create_purchase_order(*args, **kwargs) -> Dict[str, Any]:
    """Records a supplier delivery: stock, buying price, supplier balance, and payment. Runs as one database transaction."""
    return await run_transaction(_create_purchase_order_tx, *args, **kwargs)


WALLETS = ["cash", "jazzcash", "easypaisa", "nayapay", "bank"]


async def _pay_supplier_tx(supplier_id: str, data) -> Dict[str, Any]:
    """Payment to a supplier outside a delivery (SRS UC-02, FR-02).

    Refused when larger than the balance owed; reduces the balance, adds to
    total paid, and posts a cash book expense (category supplier_payment, which
    is not counted as an operating expense in profit).
    """
    db = get_database()
    if data.client_id:
        existing = await db["supplier_payments"].find_one({"client_id": data.client_id})
        if existing:
            existing["id"] = existing["_id"]
            existing["duplicate"] = True
            return existing
    supplier = await get_supplier_by_id(supplier_id)
    if not supplier:
        raise LookupError("Supplier not found.")
    wallet = (data.wallet or "cash").lower()
    if wallet not in WALLETS:
        raise ValueError(f"Unknown wallet '{data.wallet}'.")
    owed = float(supplier.get("balance_owed", 0.0))
    if data.amount <= 0:
        raise ValueError("Payment amount must be greater than zero.")
    if data.amount > owed + 1e-9:
        raise ValueError(f"Payment is larger than the balance owed (Rs. {owed:.0f}).")
    now = utc_now_iso()
    pay_id = str(uuid.uuid4())
    await db["suppliers"].update_one(
        {"_id": supplier_id},
        {"$inc": {"total_paid": data.amount, "balance_owed": -data.amount}, "$set": {"updated_at": now}},
    )
    doc = {
        "_id": pay_id, "client_id": data.client_id, "supplier_id": supplier_id,
        "supplier_name": supplier["name"], "amount": data.amount, "wallet": wallet,
        "note": data.note or "", "date": now,
    }
    await db["supplier_payments"].insert_one(doc)
    await db["expenses"].insert_one({
        "_id": str(uuid.uuid4()), "category": "supplier_payment", "amount": data.amount,
        "payment_method": wallet, "note": f"Payment to supplier {supplier['name']}",
        "source_type": "supplier_payment", "source_id": pay_id, "date": now,
    })
    doc["id"] = pay_id
    doc["new_balance_owed"] = round(owed - data.amount, 2)
    return doc


async def pay_supplier(supplier_id: str, data) -> Dict[str, Any]:
    """Supplier payment: balance and cash book together. Runs as one database transaction."""
    return await run_transaction(_pay_supplier_tx, supplier_id, data)


async def get_supplier_history(supplier_id: str) -> List[Dict[str, Any]]:
    """Purchases and payments for one supplier, newest first."""
    db = get_database()
    rows: List[Dict[str, Any]] = []
    for po in await db["purchase_orders"].find({"supplier_id": supplier_id}).to_list(1000):
        rows.append({"type": "purchase", "id": po["_id"], "date": po.get("date", ""),
                     "amount": po.get("total_cost", 0.0), "paid": po.get("amount_paid_now", 0.0),
                     "items": len(po.get("line_items", []))})
    for p in await db["supplier_payments"].find({"supplier_id": supplier_id}).to_list(1000):
        rows.append({"type": "payment", "id": p["_id"], "date": p.get("date", ""),
                     "amount": p.get("amount", 0.0), "wallet": p.get("wallet")})
    rows.sort(key=lambda r: r.get("date", ""), reverse=True)
    return rows
