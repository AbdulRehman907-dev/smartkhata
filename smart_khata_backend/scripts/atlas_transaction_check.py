"""Checks database transactions against a real MongoDB Atlas cluster.

Reads MONGO_URI from smart_khata_backend/.env (or the environment), runs every
check in a new scratch database, and drops that database at the end. Your
real shop data is never touched.

    py -3.13 scripts/atlas_transaction_check.py
"""
import os
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()
uri = os.environ.get("MONGO_URI", "")
if not uri or uri.startswith(("mongodb://localhost", "mongodb://127.0.0.1")):
    sys.exit("MONGO_URI with an Atlas connection string is not set (put it in smart_khata_backend/.env).")

SCRATCH_DB = f"smart_khata_txn_check_{uuid.uuid4().hex[:8]}"
os.environ["DATABASE_NAME"] = SCRATCH_DB
os.environ.setdefault("SECRET_KEY", uuid.uuid4().hex * 2)

from fastapi.testclient import TestClient  # noqa: E402
import app.database as database  # noqa: E402
import app.services.order_service as order_service  # noqa: E402
from app.main import app  # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append((name, ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}{' — ' + detail if detail else ''}")


try:
    with TestClient(app, raise_server_exceptions=False) as c:
        reg = c.post("/api/auth/register", json={"username": f"txn_{uuid.uuid4().hex[:6]}", "password": "password123", "name": "Txn Check"})
        on_atlas = not isinstance(database._raw_instance(), database.InMemoryDatabase)
        check("connected to Atlas (not the in-memory store)", on_atlas)
        if not on_atlas:
            raise SystemExit("Not connected to Atlas; stopping.")
        check("register shop + owner on Atlas", reg.status_code == 200, str(reg.status_code))
        H = {"Authorization": "Bearer " + reg.json()["access_token"]}

        prod = c.post("/api/products", json={"name": "Rice", "category": "Grocery", "unit": "kg",
                                             "buying_price": 80, "selling_price": 100, "current_stock": 10}, headers=H).json()
        cust = c.post("/api/customers", json={"name": "Ali", "phone": "0311"}, headers=H).json()

        sale = c.post("/api/orders", json={"line_items": [{"product_id": prod["id"], "quantity": 2}],
                                           "payment_method": "credit", "customer_id": cust["id"]}, headers=H)
        check("normal sale commits", sale.status_code == 200 and sale.json().get("invoice_no") == 1, str(sale.status_code))
        check("transactions are active on this cluster", database._transactions_supported is True,
              f"_transactions_supported={database._transactions_supported}")

        # A sale that crashes after stock and khata changed must roll back
        real = order_service._next_invoice_no

        async def boom():
            raise RuntimeError("simulated crash")

        order_service._next_invoice_no = boom
        crash = c.post("/api/orders", json={"line_items": [{"product_id": prod["id"], "quantity": 3}],
                                            "payment_method": "credit", "customer_id": cust["id"]}, headers=H)
        order_service._next_invoice_no = real
        stock = c.get(f"/api/products/{prod['id']}", headers=H).json()["current_stock"]
        bal = c.get(f"/api/customers/{cust['id']}", headers=H).json()["balance_due"]
        check("crashed sale rolled back", crash.status_code == 500 and stock == 8 and bal == 200,
              f"status={crash.status_code} stock={stock} balance={bal}")

        # A purchase with a missing product must leave everything unchanged
        sup = c.post("/api/suppliers", json={"name": "Farooq", "phone": "0300"}, headers=H).json()
        bad = c.post("/api/suppliers/purchase-orders", json={
            "supplier_id": sup["id"], "amount_paid_now": 50,
            "line_items": [{"product_id": prod["id"], "quantity": 5, "unit_cost": 70},
                           {"product_id": "missing", "quantity": 1, "unit_cost": 1}]}, headers=H)
        stock = c.get(f"/api/products/{prod['id']}", headers=H).json()["current_stock"]
        total = c.get(f"/api/suppliers/{sup['id']}", headers=H).json().get("total_purchased", 0)
        check("failed purchase rolled back", bad.status_code == 400 and stock == 8 and total == 0,
              f"status={bad.status_code} stock={stock} supplier_total={total}")

        # Overselling is refused by the conditional update
        over = c.post("/api/orders", json={"line_items": [{"product_id": prod["id"], "quantity": 9}],
                                           "payment_method": "cash"}, headers=H)
        check("cannot sell more than stock", over.status_code == 400, str(over.status_code))

        # Return + refund commit together
        ret = c.post(f"/api/orders/{sale.json()['id']}/returns", json={
            "order_id": sale.json()["id"], "lines": [{"product_id": prod["id"], "quantity": 1}]}, headers=H)
        check("return commits", ret.status_code == 200 and ret.json()["credit_adjustment"] == 100.0, str(ret.status_code))
finally:
    from pymongo import MongoClient
    MongoClient(uri, serverSelectionTimeoutMS=10000).drop_database(SCRATCH_DB)
    print(f"Dropped scratch database {SCRATCH_DB}")

failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
