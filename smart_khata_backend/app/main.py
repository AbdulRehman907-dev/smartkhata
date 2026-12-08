import math
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from app.routers import (
    auth, inventory, suppliers, customers, orders,
    employees, attendance, payroll, cashbook, reports,
    forecast, restock, ai, sync, invoice, backup, app_update
)
from app.models.schemas import utc_now_iso
from app.database import set_current_shop as _set_shop, reset_current_shop as _reset_shop

DEMO_SHOP_ID = "shop-demo"
TENANT_COLLECTIONS = [
    "users", "products", "suppliers", "purchases", "customers", "orders", "returns", "khata_history",
    "employees", "attendance", "leave_requests", "payroll", "payroll_runs", "expenses", "cashbook",
    "stock_adjustments", "supplier_payments", "voice_actions", "voice_feedback", "wallet_transfers", "customer_payments", "purchase_orders",
]


class TenantContextMiddleware:
    """Starts every request with no shop selected; the auth dependency sets it."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        token = _set_shop(None)
        try:
            await self.app(scope, receive, send)
        finally:
            _reset_shop(token)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup seeding logic
    from app.database import get_database, set_mock_db
    from app.auth.security import hash_password
    import uuid

    from app.database import get_raw_database, set_current_shop, reset_current_shop

    try:
        raw = get_raw_database()
        existing_owner = await raw["users"].find_one({"username": "admin"})
    except Exception as e:
        # A configured cloud database that cannot be reached must stop the
        # server: silently using the in-memory store would lose every record
        # on restart. Set ALLOW_MEMORY_FALLBACK=1 to allow it for demos.
        from app.database import remote_mongo_configured
        if remote_mongo_configured() and os.getenv("ALLOW_MEMORY_FALLBACK") != "1":
            raise RuntimeError(f"Cannot connect to MongoDB at MONGO_URI: {e}") from e
        print(f"Database connection error ({e}), switching to In-Memory store.")
        set_mock_db(True)
        raw = get_raw_database()
        existing_owner = await raw["users"].find_one({"username": "admin"})

    # Demo shop that owns the seeded data and any records created before
    # shops existed (one-time migration of legacy data without a shop_id).
    if not await raw["shops"].find_one({"_id": DEMO_SHOP_ID}):
        await raw["shops"].insert_one({
            "_id": DEMO_SHOP_ID, "name": "Tariq Kiryana Store (Demo)", "store_type": "Kiryana / General Store",
            "city": "Sahiwal", "owner_user_id": existing_owner["_id"] if existing_owner else None,
            "next_invoice_no": 1, "is_active": True, "created_at": utc_now_iso(),
        })
    for col in TENANT_COLLECTIONS:
        try:
            await raw[col].update_many({"shop_id": {"$exists": False}}, {"$set": {"shop_id": DEMO_SHOP_ID}})
        except Exception as e:
            print(f"shop_id migration skipped for {col}: {e}")

    if not existing_owner:
        await raw["users"].insert_one({
            "_id": str(uuid.uuid4()),
            "shop_id": DEMO_SHOP_ID,
            "username": "admin",
            "hashed_password": hash_password("admin123"),
            "name": "Tariq Kiryana Owner",
            "role": "owner",
            "employee_id": None,
            "is_active": True,
        })

    # Seed Employee / Staff Account if not exists
    existing_staff = await raw["users"].find_one({"username": "staff"})
    if not existing_staff:
        await raw["users"].insert_one({
            "_id": str(uuid.uuid4()),
            "shop_id": DEMO_SHOP_ID,
            "username": "staff",
            "hashed_password": hash_password("staff123"),
            "name": "Ali Cashier",
            "role": "employee",
            "employee_id": "EMP-101",
            "is_active": True,
        })

    # Everything below is seeded into the demo shop.
    shop_token = set_current_shop(DEMO_SHOP_ID)
    db = get_database()

    # Seed Sample Kiryana Products if empty
    prod_count = await db["products"].count_documents({})
    if prod_count == 0:
        await db["products"].insert_many([
            {
                "_id": str(uuid.uuid4()),
                "id": "prod-001",
                "name": "Basmati Rice (Super Kernal)",
                "urdu_name": "چاول super kernel",
                "category": "Grains",
                "selling_price": 320.0,
                "buying_price": 280.0,
                "current_stock": 50.0,
                "unit": "kg",
                "low_stock_threshold": 10.0,
                "supplier_id": None,
                "updated_at": utc_now_iso()
            },
            {
                "_id": str(uuid.uuid4()),
                "id": "prod-002",
                "name": "Chakki Atta (Wheat Flour)",
                "urdu_name": "گندم کا آٹا",
                "category": "Flour",
                "selling_price": 140.0,
                "buying_price": 120.0,
                "current_stock": 100.0,
                "unit": "kg",
                "low_stock_threshold": 15.0,
                "supplier_id": None,
                "updated_at": utc_now_iso()
            },
            {
                "_id": str(uuid.uuid4()),
                "id": "prod-003",
                "name": "White Sugar",
                "urdu_name": "چینی",
                "category": "Grocery",
                "selling_price": 150.0,
                "buying_price": 135.0,
                "current_stock": 80.0,
                "unit": "kg",
                "low_stock_threshold": 20.0,
                "supplier_id": None,
                "updated_at": utc_now_iso()
            },
            {
                "_id": str(uuid.uuid4()),
                "id": "prod-004",
                "name": "Cooking Oil (1 Litre)",
                "urdu_name": "کھانا پکانے کا تیل",
                "category": "Grocery",
                "selling_price": 470.0,
                "buying_price": 420.0,
                "current_stock": 40.0,
                "unit": "litre",
                "low_stock_threshold": 10.0,
                "supplier_id": None,
                "updated_at": utc_now_iso()
            },
            {
                "_id": str(uuid.uuid4()),
                "id": "prod-005",
                "name": "Desi Ghee (500g)",
                "urdu_name": "دیسی گھی",
                "category": "Dairy",
                "selling_price": 650.0,
                "buying_price": 580.0,
                "current_stock": 25.0,
                "unit": "piece",
                "low_stock_threshold": 8.0,
                "supplier_id": None,
                "updated_at": utc_now_iso()
            }
        ])

    # Seed Sample Customers if empty
    cust_count = await db["customers"].count_documents({})
    if cust_count == 0:
        await db["customers"].insert_many([
            {
                "_id": str(uuid.uuid4()),
                "id": "cust-001",
                "name": "Muhammad Ali",
                "phone": "03001234567",
                "address": "House 12, Block A",
                "balance_due": 1200.0,
                "credit_limit": 5000.0
            },
            {
                "_id": str(uuid.uuid4()),
                "id": "cust-002",
                "name": "Tariq Mahmood",
                "phone": "03129876543",
                "address": "Shop 4, Main Bazaar",
                "balance_due": 0.0,
                "credit_limit": 10000.0
            }
        ])

    # Seed Sample Employees if empty
    emp_count = await db["employees"].count_documents({})
    if emp_count == 0:
        await db["employees"].insert_many([
            {
                "_id": "EMP-101",
                "id": "EMP-101",
                "name": "Ali Cashier",
                "role_title": "Cashier",
                "salary_type": "monthly",
                "salary_rate": 25000.0,
                "phone": "03211112233",
                "casual_leave_quota": 12,
                "sick_leave_quota": 8,
                "leaves_taken": 0,
                "active": True,
                "user_account_id": None,
                "updated_at": utc_now_iso()
            },
            {
                "_id": str(uuid.uuid4()),
                "id": "EMP-102",
                "name": "Bilal Helper",
                "role_title": "Helper",
                "salary_type": "daily",
                "salary_rate": 800.0,
                "phone": "03329988776",
                "casual_leave_quota": 12,
                "sick_leave_quota": 8,
                "leaves_taken": 0,
                "active": True,
                "user_account_id": None,
                "updated_at": utc_now_iso()
            }
        ])

    # Seed Sample Orders if empty
    order_count = await db["orders"].count_documents({})
    if order_count == 0:
        now_ts = utc_now_iso()
        await db["orders"].insert_many([
            {
                "_id": str(uuid.uuid4()),
                "id": "ORD-1001",
                "line_items": [
                    {
                        "product_id": "prod-001",
                        "product_name": "Basmati Rice (Super Kernal)",
                        "category": "Grains",
                        "buying_price": 280.0,
                        "unit_price": 320.0,
                        "quantity": 2.0,
                        "line_total": 640.0
                    },
                    {
                        "product_id": "prod-003",
                        "product_name": "White Sugar",
                        "category": "Grocery",
                        "buying_price": 135.0,
                        "unit_price": 150.0,
                        "quantity": 3.0,
                        "line_total": 450.0
                    }
                ],
                "subtotal": 1090.0,
                "discount": 0.0,
                "total_amount": 1090.0,
                "payment_method": "cash",
                "amount_paid_now": 1090.0,
                "amount_added_to_khata": 0.0,
                "customer_id": "cust-002",
                "customer_name": "Tariq Mahmood",
                "created_at": now_ts
            },
            {
                "_id": str(uuid.uuid4()),
                "id": "ORD-1002",
                "line_items": [
                    {
                        "product_id": "prod-004",
                        "product_name": "Cooking Oil (1 Litre)",
                        "category": "Grocery",
                        "buying_price": 420.0,
                        "unit_price": 470.0,
                        "quantity": 2.0,
                        "line_total": 940.0
                    },
                    {
                        "product_id": "prod-002",
                        "product_name": "Chakki Atta (Wheat Flour)",
                        "category": "Flour",
                        "buying_price": 120.0,
                        "unit_price": 140.0,
                        "quantity": 5.0,
                        "line_total": 700.0
                    }
                ],
                "subtotal": 1640.0,
                "discount": 0.0,
                "total_amount": 1640.0,
                "payment_method": "credit",
                "amount_paid_now": 0.0,
                "amount_added_to_khata": 1640.0,
                "customer_id": "cust-001",
                "customer_name": "Muhammad Ali",
                "created_at": now_ts
            },
            {
                "_id": str(uuid.uuid4()),
                "id": "ORD-1003",
                "line_items": [
                    {
                        "product_id": "prod-005",
                        "product_name": "Desi Ghee (500g)",
                        "category": "Dairy",
                        "buying_price": 580.0,
                        "unit_price": 650.0,
                        "quantity": 1.0,
                        "line_total": 650.0
                    }
                ],
                "subtotal": 650.0,
                "discount": 0.0,
                "total_amount": 650.0,
                "payment_method": "cash",
                "amount_paid_now": 650.0,
                "amount_added_to_khata": 0.0,
                "customer_id": None,
                "customer_name": "Walk-in Customer",
                "created_at": now_ts
            }
        ])

    # Older seeds gave the demo employee a random _id; keep the staff login linked to it.
    staff = await raw["users"].find_one({"username": "staff"})
    if staff and staff.get("employee_id") and not await db["employees"].find_one({"_id": staff["employee_id"]}):
        legacy = await db["employees"].find_one({"id": staff["employee_id"]})
        if legacy:
            await raw["users"].update_one({"_id": staff["_id"]}, {"$set": {"employee_id": legacy["_id"]}})

    reset_current_shop(shop_token)
    yield

app = FastAPI(
    title="Smart Khata API",
    description="AI-Powered Shop Management Backend for Pakistani Kiryana Stores",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(TenantContextMiddleware)


def _json_safe(value):
    """NaN and Infinity as text, so they can be written as JSON."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


@app.exception_handler(RequestValidationError)
async def refused_request(request: Request, exc: RequestValidationError):
    # FastAPI's own reply repeats the value it refused. A NaN or Infinity sent by another program cannot be written
    # back as JSON, so the reply failed with a server error instead of a 422.
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(_json_safe(exc.errors()))})

# Enable CORS for Flutter mobile client and Web
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include Routers
app.include_router(auth.router)
app.include_router(inventory.router)
app.include_router(suppliers.router)
app.include_router(customers.router)
app.include_router(orders.router)
app.include_router(employees.router)
app.include_router(attendance.router)
app.include_router(payroll.router)
app.include_router(cashbook.router)
app.include_router(reports.router)
app.include_router(forecast.router)
app.include_router(restock.router)
app.include_router(ai.router)
app.include_router(sync.router)
app.include_router(invoice.router)
app.include_router(backup.router)
app.include_router(app_update.router)

@app.get("/")
async def root():
    return {
        "status": "online",
        "app": "Smart Khata API",
        "version": "1.0.0",
        "docs_url": "/docs"
    }
