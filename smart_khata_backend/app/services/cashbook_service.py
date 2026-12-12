import uuid
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone, timedelta
from app.database import get_database
from app.models.schemas import ExpenseCreate, WalletTransferCreate, utc_now_iso

WALLETS = ["cash", "jazzcash", "easypaisa", "nayapay", "bank"]

# Cash outflows that are not operating expenses: buying stock is counted through
# cost of goods sold, refunds reduce revenue, and transfers only move money
# between wallets (SRS FR-08, FR-10).
NON_PROFIT_EXPENSE_CATEGORIES = {"purchases", "supplier", "supplier_payment", "refund", "transfer"}


def _num(value: Any, default: float = 0.0) -> float:
    """A saved number. An empty (null) field, which an older record can have, counts as a missing one."""
    return default if value is None else float(value)


def _wallet(method: Optional[str]) -> str:
    m = (method or "cash").lower()
    return m if m in WALLETS else "cash"


def _today_local() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=5)).strftime("%Y-%m-%d")


def _pk_days(start_date: str, end_date: str) -> Dict[str, str]:
    """Pakistan days as bounds on saved UTC timestamps: a Pakistan day runs from 19:00 UTC the day before, so a
    sale at 1:30 am counts on its own day. A bare date (one typed in) still falls inside its own day."""
    try:
        start = datetime.strptime(start_date[:10], "%Y-%m-%d") - timedelta(hours=5)
        end = datetime.strptime(end_date[:10], "%Y-%m-%d") + timedelta(hours=19)
    except (TypeError, ValueError):
        raise ValueError("Dates must look like YYYY-MM-DD.")
    return {"$gte": start.strftime("%Y-%m-%dT%H:%M:%S"), "$lt": end.strftime("%Y-%m-%dT%H:%M:%S")}


class InsufficientBalanceError(ValueError):
    pass


async def get_wallet_balances() -> Dict[str, float]:
    return (await get_cashbook_ledger())["wallet_balances"]


async def _check_balance(wallet: str, amount: float, override: bool) -> None:
    if override:
        return
    balance = (await get_wallet_balances()).get(wallet, 0.0)
    if amount > balance:
        raise InsufficientBalanceError(
            f"Insufficient balance in {wallet} wallet (Rs. {balance:.0f}). "
            f"Confirm with override to record it anyway."
        )


async def create_expense(data: ExpenseCreate, check_balance: bool = False) -> Dict[str, Any]:
    """Records an expense. Manual expenses check the wallet balance first (FR-08)."""
    db = get_database()
    if data.amount <= 0:
        raise ValueError("Expense amount must be greater than zero.")
    if data.client_id:
        existing = await db["expenses"].find_one({"client_id": data.client_id})
        if existing:
            existing["id"] = existing["_id"]
            existing["duplicate"] = True
            return existing
    wallet = _wallet(data.payment_method)
    if check_balance:
        await _check_balance(wallet, data.amount, data.override)

    now = utc_now_iso()
    doc = data.model_dump()
    doc["_id"] = str(uuid.uuid4())
    doc["date"] = data.date or now
    doc["payment_method"] = wallet
    await db["expenses"].insert_one(doc)
    doc["id"] = doc["_id"]
    return doc


async def create_wallet_transfer(data: WalletTransferCreate) -> Dict[str, Any]:
    """Moves money between wallets as a linked pair of entries; never counted in profit."""
    db = get_database()
    src, dst = _wallet(data.from_wallet), _wallet(data.to_wallet)
    if data.from_wallet.lower() not in WALLETS or data.to_wallet.lower() not in WALLETS:
        raise ValueError(f"Unknown wallet. Use one of: {', '.join(WALLETS)}.")
    if src == dst:
        raise ValueError("Choose two different wallets.")
    if data.amount <= 0:
        raise ValueError("Transfer amount must be greater than zero.")
    await _check_balance(src, data.amount, data.override)

    doc = {
        "_id": str(uuid.uuid4()),
        "transfer_id": str(uuid.uuid4()),
        "from_wallet": src,
        "to_wallet": dst,
        "amount": data.amount,
        "note": data.note or "",
        "override": data.override,
        "date": utc_now_iso(),
    }
    await db["wallet_transfers"].insert_one(doc)
    doc["id"] = doc["_id"]
    return doc


async def get_expenses(category: Optional[str] = None) -> List[Dict[str, Any]]:
    db = get_database()
    query = {"category": category} if category else {}
    cursor = db["expenses"].find(query).sort("date", -1)
    expenses = await cursor.to_list(1000)
    for e in expenses:
        e["id"] = e["_id"]
    return expenses


async def get_cashbook_ledger() -> Dict[str, Any]:
    db = get_database()
    entries: List[Dict[str, Any]] = []
    wallet_balances: Dict[str, float] = {w: 0.0 for w in WALLETS}

    # 1. Money received at the time of sale
    orders = await db["orders"].find({"amount_paid_now": {"$gt": 0}}).to_list(5000)
    for o in orders:
        method = o.get("wallet") or o.get("payment_method", "cash")
        if method in ("credit", "partial"):
            method = "cash"
        entries.append({
            "type": "inflow",
            "category": "order_sale",
            "description": f"Sale Payment (Invoice #{o.get('invoice_no') or str(o['_id'])[:8]})",
            "amount": o["amount_paid_now"],
            "payment_method": _wallet(method),
            "date": o.get("created_at") or ""
        })

    # 2. Khata payments received
    payments = await db["customer_payments"].find({}).to_list(5000)
    for p in payments:
        entries.append({
            "type": "inflow",
            "category": "khata_payment",
            "description": f"Customer Payment ({p.get('note') or 'Khata payment'})",
            "amount": _num(p.get("amount")),
            "payment_method": _wallet(p.get("payment_method")),
            "date": p.get("date") or ""
        })

    # 3. Expenses, supplier payments, and salaries
    expenses = await db["expenses"].find({}).to_list(5000)
    for e in expenses:
        entries.append({
            "type": "outflow",
            "category": e.get("category") or "misc",
            "description": f"Expense: {e.get('note') or ''}",
            "amount": _num(e.get("amount")),
            "payment_method": _wallet(e.get("payment_method")),
            "date": e.get("date") or ""
        })

    # 4. Cash refunds for customer returns
    returns = await db["returns"].find({"cash_refund": {"$gt": 0}}).to_list(5000)
    for r in returns:
        entries.append({
            "type": "outflow",
            "category": "refund",
            "description": f"Refund for return on order #{str(r.get('order_id', ''))[:8]}",
            "amount": r["cash_refund"],
            "payment_method": _wallet(r.get("wallet")),
            "date": r.get("created_at") or ""
        })

    # 5. Transfers between wallets (linked pair, no effect on the total)
    transfers = await db["wallet_transfers"].find({}).to_list(5000)
    for t in transfers:
        for kind, wallet in (("outflow", t["from_wallet"]), ("inflow", t["to_wallet"])):
            entries.append({
                "type": kind,
                "category": "transfer",
                "description": f"Transfer {t['from_wallet']} → {t['to_wallet']} {t.get('note', '')}".strip(),
                "amount": t["amount"],
                "payment_method": _wallet(wallet),
                "date": t.get("date", ""),
                "transfer_id": t.get("transfer_id"),
            })

    entries.sort(key=lambda x: x.get("date", ""))

    running_balance = 0.0
    total_inflow = 0.0
    total_outflow = 0.0
    for item in entries:
        method = item["payment_method"]
        if item["type"] == "inflow":
            total_inflow += item["amount"]
            running_balance += item["amount"]
            wallet_balances[method] += item["amount"]
        else:
            total_outflow += item["amount"]
            running_balance -= item["amount"]
            wallet_balances[method] -= item["amount"]
        item["running_balance"] = round(running_balance, 2)

    return {
        "entries": list(reversed(entries)),
        "total_inflow": round(total_inflow, 2),
        "total_outflow": round(total_outflow, 2),
        "running_balance": round(running_balance, 2),
        "wallet_balances": {k: round(v, 2) for k, v in wallet_balances.items()}
    }


def _order_cogs(orders: List[Dict[str, Any]]) -> float:
    cogs = 0.0
    for o in orders:
        for item in o.get("line_items") or []:
            cogs += _num(item.get("buying_price")) * _num(item.get("quantity"))
    return cogs


def _returns_value_and_cogs(returns: List[Dict[str, Any]]) -> tuple:
    value = sum(_num(r.get("total_value")) for r in returns)
    cogs = sum(_num(l.get("buying_price")) * _num(l.get("quantity")) for r in returns for l in r.get("lines") or [])
    return value, cogs


async def get_dashboard_metrics() -> Dict[str, Any]:
    db = get_database()
    today = _pk_days(_today_local(), _today_local())  # the shop's day, in Pakistan time

    today_orders = await db["orders"].find({"created_at": today}).to_list(2000)
    today_returns = await db["returns"].find({"created_at": today}).to_list(2000)
    ret_value, ret_cogs = _returns_value_and_cogs(today_returns)

    today_revenue = sum(_num(o.get("total_amount")) for o in today_orders) - ret_value
    cogs = _order_cogs(today_orders) - ret_cogs
    today_profit = max(0.0, today_revenue - cogs)
    cash_collected_from_orders = sum(_num(o.get("amount_paid_now")) for o in today_orders)

    today_khata_payments = await db["customer_payments"].find({"date": today}).to_list(2000)
    cash_collected_from_khata = sum(_num(p.get("amount")) for p in today_khata_payments)
    total_cash_collected = cash_collected_from_orders + cash_collected_from_khata

    all_products = await db["products"].find({}).to_list(5000)
    low_stock_count = sum(1 for p in all_products
                          if _num(p.get("current_stock")) <= _num(p.get("low_stock_threshold"), 5.0))

    pending_customers = await db["customers"].find({"balance_due": {"$gt": 0}}).to_list(5000)
    pending_khata_total = sum(c.get("balance_due", 0.0) for c in pending_customers)

    present_records = await db["attendance"].find({
        "date": _today_local(),
        "status": {"$in": ["present", "half_day"]}
    }).to_list(500)

    ledger_info = await get_cashbook_ledger()

    return {
        "today_revenue": round(today_revenue, 2),
        "today_profit": round(today_profit, 2),
        "cash_collected": round(total_cash_collected, 2),
        "order_count": len(today_orders),
        "total_products": len(all_products),
        "low_stock_count": low_stock_count,
        "pending_khata_count": len(pending_customers),
        "pending_khata_total": round(pending_khata_total, 2),
        "employees_present_today": len(present_records),
        "wallet_balances": ledger_info.get("wallet_balances", {})
    }


async def get_financial_summary(start_date: str, end_date: str) -> Dict[str, Any]:
    """Revenue net of returns, COGS, gross profit, expenses, and net profit (FR-10)."""
    db = get_database()
    days = _pk_days(start_date, end_date)

    orders = await db["orders"].find({"created_at": days}).to_list(10000)
    returns = await db["returns"].find({"created_at": days}).to_list(10000)
    ret_value, ret_cogs = _returns_value_and_cogs(returns)

    total_revenue = sum(_num(o.get("total_amount")) for o in orders) - ret_value
    cogs = _order_cogs(orders) - ret_cogs
    gross_profit = total_revenue - cogs

    expenses = await db["expenses"].find({"date": days}).to_list(10000)
    total_expenses = sum(
        _num(e.get("amount")) for e in expenses
        if (e.get("category") or "").lower() not in NON_PROFIT_EXPENSE_CATEGORIES
    )

    net_profit = gross_profit - total_expenses
    ledger_info = await get_cashbook_ledger()

    return {
        "start_date": start_date,
        "end_date": end_date,
        "total_revenue": round(total_revenue, 2),
        "total_returns": round(ret_value, 2),
        "cost_of_goods_sold": round(cogs, 2),
        "gross_profit": round(gross_profit, 2),
        "total_expenses": round(total_expenses, 2),
        "net_profit": round(net_profit, 2),
        "wallet_balances": ledger_info.get("wallet_balances", {}),
        "order_count": len(orders),
        "paid_at_sale": round(sum(_num(o.get("amount_paid_now")) for o in orders), 2),
    }
