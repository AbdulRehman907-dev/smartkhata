"""Five demo stores with about two months of history, for the SRS/SDD demo (13 Dec 2026).

Three kiryana stores and two agricultural supply shops in Sahiwal and Faisalabad, like the shops visited for the
SRS. Each store is its own account (SRS: one shop per account) with its products (Urdu and English names, buying and
selling price, unit, supplier, low-stock level), suppliers and purchase orders, customers of every type (regular,
merchant, farmer, wholesaler) with khata sales, partial payments and returns, staff on monthly or daily pay with
daily attendance and a paid November payroll, expenses, and 60 days of orders for the restock forecast.

How it works: the stores are built on the in-memory database through the server's own API, one simulated day at a
time, so stock, khata, cash book and payroll follow the same rules as in the app. The finished records are then
copied to the live database in one go. Every seeded shop carries SEED_TAG, so --remove takes all five away again.

    py -3.13 scripts/seed_stores.py              # build in memory and print a summary (writes nothing)
    py -3.13 scripts/seed_stores.py --to-atlas   # build, then copy to the database in MONGO_URI (.env)
    py -3.13 scripts/seed_stores.py --remove     # delete every shop with SEED_TAG from that database

Logins (owner and staff) are written to scripts/seed_logins.local.txt, which git ignores.
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import datetime as _dt
import os
import random
import secrets
import sys
from typing import Any, Dict, List, Optional

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)

SEED_TAG = "srs-demo-5-stores"
DAYS = 60
PKT = _dt.timezone(_dt.timedelta(hours=5))
LOGINS_FILE = os.path.join(BACKEND, "scripts", "seed_logins.local.txt")

# ---------------------------------------------------------------------------
# The stores
# ---------------------------------------------------------------------------
# name, urdu, category, unit, buying, selling, low-stock level, supplier index, sales weight, typical quantity
KIRYANA = [
    ("Sugar", "چینی", "Grocery", "kg", 140, 155, 20, 0, 10, (1, 5)),
    ("Chakki Atta", "چکی آٹا", "Grocery", "kg", 108, 125, 40, 0, 10, (2, 10)),
    ("Basmati Rice", "باسمتی چاول", "Grocery", "kg", 290, 340, 15, 0, 6, (1, 5)),
    ("Sella Rice", "سیلا چاول", "Grocery", "kg", 250, 290, 15, 0, 4, (1, 5)),
    ("Daal Masoor", "دال مسور", "Pulses", "kg", 280, 320, 8, 0, 5, (0.5, 2)),
    ("Daal Chana", "دال چنا", "Pulses", "kg", 260, 300, 8, 0, 5, (0.5, 2)),
    ("Daal Mash", "دال ماش", "Pulses", "kg", 420, 480, 5, 0, 3, (0.5, 1)),
    ("Kala Chana", "کالے چنے", "Pulses", "kg", 230, 270, 6, 0, 3, (0.5, 2)),
    ("Cooking Oil", "کوکنگ آئل", "Oil & Ghee", "litre", 480, 540, 12, 1, 7, (1, 3)),
    ("Banaspati Ghee", "بناسپتی گھی", "Oil & Ghee", "kg", 500, 560, 10, 1, 6, (1, 3)),
    ("Tea Leaves 450g", "پتی 450 گرام", "Beverages", "packet", 820, 900, 8, 1, 7, (1, 2)),
    ("Milk Pack 1L", "دودھ ڈبہ", "Dairy", "packet", 255, 290, 12, 2, 8, (1, 4)),
    ("Eggs", "انڈے", "Dairy", "dozen", 300, 345, 5, 2, 7, (1, 2)),
    ("Bread", "ڈبل روٹی", "Bakery", "piece", 135, 160, 6, 2, 6, (1, 2)),
    ("Rusk", "رس", "Bakery", "packet", 150, 180, 5, 2, 3, (1, 2)),
    ("Salt", "نمک", "Spices", "packet", 48, 60, 10, 0, 4, (1, 2)),
    ("Red Chilli Powder", "لال مرچ", "Spices", "packet", 160, 190, 6, 0, 4, (1, 2)),
    ("Haldi", "ہلدی", "Spices", "packet", 110, 130, 6, 0, 3, (1, 2)),
    ("Garam Masala", "گرم مصالحہ", "Spices", "packet", 90, 110, 5, 0, 2, (1, 2)),
    ("Bath Soap", "نہانے کا صابن", "Household", "piece", 98, 120, 12, 1, 5, (1, 4)),
    ("Washing Powder 1kg", "سرف", "Household", "packet", 430, 480, 6, 1, 4, (1, 2)),
    ("Dish Soap Bar", "برتن دھونے کا صابن", "Household", "piece", 55, 70, 10, 1, 3, (1, 3)),
    ("Shampoo Sachet", "شیمپو ساشے", "Household", "piece", 9, 12, 40, 1, 3, (2, 10)),
    ("Biscuits", "بسکٹ", "Snacks", "packet", 28, 35, 30, 2, 6, (1, 6)),
    ("Cold Drink 1.5L", "کولڈ ڈرنک", "Beverages", "piece", 170, 200, 10, 2, 5, (1, 3)),
    ("Mineral Water 1.5L", "پانی کی بوتل", "Beverages", "piece", 85, 110, 12, 2, 4, (1, 6)),
    ("Matchbox", "ماچس", "Household", "piece", 8, 10, 30, 1, 3, (1, 5)),
    ("Vermicelli", "سویاں", "Grocery", "packet", 75, 90, 6, 0, 2, (1, 2)),
]
AGRI = [
    ("Urea 50kg", "یوریا", "Fertilizer", "bag", 4400, 4650, 30, 0, 10, (1, 8)),
    ("DAP 50kg", "ڈی اے پی", "Fertilizer", "bag", 12800, 13400, 15, 0, 8, (1, 5)),
    ("Nitrophos 50kg", "نائٹروفاس", "Fertilizer", "bag", 8800, 9300, 10, 0, 4, (1, 4)),
    ("Gypsum 50kg", "جپسم", "Fertilizer", "bag", 650, 800, 20, 0, 3, (2, 10)),
    ("Zinc Sulphate 3kg", "زنک سلفیٹ", "Fertilizer", "packet", 1100, 1300, 10, 0, 3, (1, 3)),
    ("Wheat Seed 50kg", "گندم کا بیج", "Seeds", "bag", 7400, 8200, 10, 1, 9, (1, 4)),
    ("Berseem Seed", "برسیم کا بیج", "Seeds", "kg", 900, 1050, 20, 1, 4, (2, 10)),
    ("Mustard Seed", "سرسوں کا بیج", "Seeds", "kg", 750, 900, 10, 1, 2, (1, 5)),
    ("Oat Fodder Seed", "جئی کا بیج", "Seeds", "kg", 260, 320, 40, 1, 3, (10, 40)),
    ("Wheat Weedicide 500ml", "جڑی بوٹی مار دوا", "Pesticide", "bottle", 1650, 1900, 10, 2, 5, (1, 4)),
    ("Insecticide 1L", "کیڑے مار دوا", "Pesticide", "litre", 2100, 2450, 8, 2, 4, (1, 3)),
    ("Fungicide 500g", "پھپھوندی کش دوا", "Pesticide", "packet", 1300, 1550, 6, 2, 2, (1, 2)),
    ("Spray Pump 16L", "سپرے پمپ", "Tools", "piece", 5200, 6000, 3, 2, 1, (1, 1)),
    ("Kassi", "کسی", "Tools", "piece", 1400, 1700, 4, 2, 1, (1, 1)),
    ("Jute Bag", "بوری", "Tools", "piece", 140, 180, 50, 0, 2, (5, 30)),
]

FIRST = ("Muhammad Ali Usman Bilal Imran Kashif Shahid Tariq Asif Nadeem Zubair Farhan Waseem Naveed Sajid Arshad "
         "Javed Khalid Rizwan Adnan Faisal Hamza Saqib Naeem Rashid Azhar Shafiq Yasir Abid Iqbal").split()
LAST = "Ahmed Khan Raza Iqbal Hussain Butt Malik Rana Javed Shah Gill Bajwa Cheema Anwar Saleem Akhtar Nawaz".split()
WOMEN = "Nasreen Bibi|Shamim Akhtar|Rubina Kausar|Parveen Bibi|Zahida Perveen|Sadia Noreen|Kalsoom Bibi".split("|")
VILLAGE_FIRST = ("Allah Ditta|Ghulam Rasool|Muhammad Boota|Noor Ahmed|Jahangir|Manzoor Hussain|Fazal Din|Ghulam Nabi|"
                 "Muhammad Ashraf|Sher Muhammad|Mehr Din|Barkat Ali|Abdul Sattar|Riaz Ahmed|Haq Nawaz").split("|")

STORES: List[Dict[str, Any]] = [
    dict(key="bismillah", name="Bismillah Kiryana Store", kind="kiryana", city="Sahiwal",
         address="Farid Town, Sahiwal", owner="Muhammad Akram", catalog=KIRYANA, price_shift=0, orders_a_day=10,
         suppliers=[("Al-Fazal Traders", "Ghalla Mandi, Sahiwal"), ("Sahiwal Oil & Ghee Agency", "Jinnah Road, Sahiwal"),
                    ("Noor Dairy & Bakery Supply", "High Street, Sahiwal")],
         employees=[("Waqas Ahmed", "Cashier", "monthly", 28000, True), ("Saleem Masih", "Helper", "daily", 1200, False)],
         customers=dict(regular=14, merchant=2, wholesaler=0, farmer=2),
         streets="Farid Town|Fareed Town Block B|Shadman Town|Kareem Park|College Road", rent=45000),
    dict(key="madina", name="Madina General Store", kind="kiryana", city="Faisalabad",
         address="Peoples Colony No. 1, Faisalabad", owner="Haji Abdul Ghafoor", catalog=KIRYANA, price_shift=0.03,
         orders_a_day=14,
         suppliers=[("Faisal Grain Market Traders", "Ghalla Mandi, Faisalabad"),
                    ("Lyallpur Edible Oil Distributors", "Jhang Road, Faisalabad"),
                    ("Rehmat Dairy Distributors", "Susan Road, Faisalabad")],
         employees=[("Kamran Shahzad", "Cashier", "monthly", 32000, True),
                    ("Adeel Abbas", "Salesman", "monthly", 26000, False),
                    ("Mushtaq Ali", "Loader", "daily", 1300, False)],
         customers=dict(regular=18, merchant=3, wholesaler=2, farmer=1),
         streets="Peoples Colony|D Ground|Gulberg|Madina Town|Kohinoor City", rent=70000),
    dict(key="alrehman", name="Al-Rehman Kiryana", kind="kiryana", city="Sahiwal",
         address="Chak 89/6-R, Sahiwal", owner="Rana Shahid Mehmood", catalog=KIRYANA[:20], price_shift=-0.02,
         orders_a_day=6,
         suppliers=[("Al-Fazal Traders", "Ghalla Mandi, Sahiwal"), ("Chichawatni Wholesale Mart", "Chichawatni")],
         employees=[("Imran Bhatti", "Helper", "daily", 1000, False)],
         customers=dict(regular=6, merchant=0, wholesaler=0, farmer=6),
         streets="Chak 89/6-R|Chak 90/6-R|Chak 88/6-R", rent=15000),
    dict(key="kissan", name="Kissan Zarai Markaz", kind="agri", city="Sahiwal",
         address="Pakpattan Road, Sahiwal", owner="Chaudhry Muhammad Aslam", catalog=AGRI, price_shift=0,
         orders_a_day=4,
         suppliers=[("Sahiwal Fertilizer Dealers", "Grain Market, Sahiwal"), ("Punjab Seed Corporation Depot", "Sahiwal"),
                    ("Green Crop Sciences", "Multan Road, Sahiwal")],
         employees=[("Abdul Majeed", "Munshi", "monthly", 30000, True), ("Nazir Ahmed", "Labourer", "daily", 1500, False)],
         customers=dict(regular=1, merchant=1, wholesaler=1, farmer=12),
         streets="Chak 101/9-L|Chak 95/6-R|Chak 48/5-L|Noor Shah|Harappa", rent=40000),
    dict(key="pakzarai", name="Pak Zarai Store", kind="agri", city="Faisalabad",
         address="Jhang Road, Faisalabad", owner="Malik Tanveer Ahmed", catalog=AGRI[:12] + AGRI[13:], price_shift=0.02,
         orders_a_day=3,
         suppliers=[("Lyallpur Agro Chemicals", "Jhang Road, Faisalabad"), ("Faisalabad Seed House", "Samundri Road")],
         employees=[("Shafqat Ali", "Salesman", "monthly", 28000, True)],
         customers=dict(regular=1, merchant=0, wholesaler=1, farmer=10),
         streets="Chak 204 RB|Chak 72 JB|Khurrianwala|Samundri Road|Jaranwala Road", rent=50000),
]

# ---------------------------------------------------------------------------
# Simulated clock: every "now" the server reads during the build is the simulated moment
# ---------------------------------------------------------------------------
_REAL_DT, _REAL_DATE = _dt.datetime, _dt.date


class _Clock:
    at: Optional[_dt.datetime] = None  # aware


class _SimMeta(type):
    def __instancecheck__(cls, obj):
        return isinstance(obj, _REAL_DT)


class _SimDatetime(_REAL_DT, metaclass=_SimMeta):
    @classmethod
    def now(cls, tz=None):
        if _Clock.at is None:
            return _REAL_DT.now(tz)
        return _Clock.at.astimezone(tz) if tz else _Clock.at.astimezone(PKT).replace(tzinfo=None)

    @classmethod
    def utcnow(cls):
        return cls.now(_dt.timezone.utc).replace(tzinfo=None)

    @classmethod
    def today(cls):
        return cls.now()


class _SimDateMeta(type):
    def __instancecheck__(cls, obj):
        return isinstance(obj, _REAL_DATE)


class _SimDate(_REAL_DATE, metaclass=_SimDateMeta):
    @classmethod
    def today(cls):
        return _SimDatetime.now().date()


def _install_clock() -> None:
    _dt.datetime, _dt.date = _SimDatetime, _SimDate
    for name, mod in list(sys.modules.items()):
        if name == "app" or name.startswith("app."):
            if getattr(mod, "datetime", None) is _REAL_DT:
                mod.datetime = _SimDatetime
            if getattr(mod, "date", None) is _REAL_DATE:
                mod.date = _SimDate


def _remove_clock() -> None:
    _dt.datetime, _dt.date = _REAL_DT, _REAL_DATE
    for name, mod in list(sys.modules.items()):
        if name == "app" or name.startswith("app."):
            if getattr(mod, "datetime", None) is _SimDatetime:
                mod.datetime = _REAL_DT
            if getattr(mod, "date", None) is _SimDate:
                mod.date = _REAL_DATE
    _Clock.at = None


def _set_time(day: _REAL_DATE, hour: float) -> None:
    h, m = int(hour), int((hour % 1) * 60)
    _Clock.at = _REAL_DT(day.year, day.month, day.day, h, m, random.randint(0, 59), tzinfo=PKT)


# ---------------------------------------------------------------------------
# Building the stores in memory
# ---------------------------------------------------------------------------
class Shop:
    def __init__(self, spec: Dict[str, Any], client, rng: random.Random):
        self.spec, self.c, self.rng = spec, client, rng
        self.h: Dict[str, str] = {}
        self.shop_id = ""
        self.products: List[Dict[str, Any]] = []  # spec + id + stock
        self.suppliers: List[str] = []
        self.customers: List[Dict[str, Any]] = []
        self.employees: List[Dict[str, Any]] = []
        self.orders: List[Dict[str, Any]] = []
        self.logins: List[str] = []
        self.skipped = 0

    async def call(self, method: str, path: str, ok=(200, 201), **kw) -> Any:
        r = await self.c.request(method, path, headers=self.h, **kw)
        if r.status_code not in ok:
            raise RuntimeError(f"{self.spec['key']} {method} {path} -> {r.status_code} {r.text[:200]}")
        return r.json()

    async def open(self, day: _REAL_DATE) -> None:
        from app.auth.security import create_access_token
        from app.database import get_raw_database
        s, rng = self.spec, self.rng
        _set_time(day, 9)
        password = secrets.token_urlsafe(9)
        r = await self.c.post("/api/auth/register", json={
            "username": f"{s['key']}_owner", "password": password, "name": s["owner"], "store_name": s["name"],
            "store_type": "Kiryana / General Store" if s["kind"] == "kiryana" else "Agricultural Supply (Zarai Markaz)",
            "phone": _phone(rng), "city": s["city"]})
        assert r.status_code == 200, r.text
        self.shop_id = r.json()["shop_id"]
        raw = get_raw_database()
        user = await raw["users"].find_one({"username": f"{s['key']}_owner"})
        await raw["shops"].update_one({"_id": self.shop_id}, {"$set": {"seed": SEED_TAG, "address": s["address"]}})
        # The build runs at past times; a long-lived token keeps working until the build ends
        self.h = {"Authorization": "Bearer " + create_access_token({"sub": user["_id"], "shop_id": self.shop_id},
                                                                   _dt.timedelta(days=3650))}
        self.logins.append(f"{s['name']} ({s['city']}): owner {s['key']}_owner / {password}")

        for name, address in s["suppliers"]:
            sup = await self.call("POST", "/api/suppliers", json={"name": name, "phone": _phone(rng),
                                                                  "address": address})
            self.suppliers.append(sup["id"])
        for (name, urdu, cat, unit, buy, sell, low, sup, weight, qty) in s["catalog"]:
            f = 1 + s["price_shift"]
            buy, sell = _round(buy * f), _round(sell * f)
            start = low * rng.uniform(3, 6)
            start = round(start) if unit not in ("kg", "litre") else round(start, 1)
            sup = min(sup, len(self.suppliers) - 1)
            p = await self.call("POST", "/api/products", json={
                "name": name, "urdu_name": urdu, "category": cat, "unit": unit, "buying_price": buy,
                "selling_price": sell, "current_stock": start, "low_stock_threshold": low,
                "supplier_id": self.suppliers[sup]})
            self.products.append(dict(id=p["id"], name=name, unit=unit, buy=buy, sell=sell, low=low, weight=weight,
                                      qty=qty, sup=sup, stock=start))
        await self._customers()
        for i, (name, role, pay, rate, login) in enumerate(s["employees"]):
            body = {"name": name, "role_title": role, "salary_type": pay, "salary_rate": rate, "phone": _phone(rng)}
            if login:
                pw = secrets.token_urlsafe(9)
                user_name = f"{s['key']}_{role.lower()}"
                body.update(create_login=True, username=user_name, password=pw)
                self.logins.append(f"    staff {user_name} / {pw} ({name}, {role})")
            e = await self.call("POST", "/api/employees", json=body)
            self.employees.append(dict(id=e["id"], name=name, off=(4 + i) % 7))  # weekly day off

    async def _customers(self) -> None:
        s, rng = self.spec, self.rng
        streets = s["streets"].split("|")
        used = set()
        agri = s["kind"] == "agri"
        for kind, count in s["customers"].items():
            for _ in range(count):
                while True:
                    if kind == "farmer":
                        name = f"{rng.choice(VILLAGE_FIRST)} {rng.choice(LAST)}"
                    elif kind == "regular" and rng.random() < 0.25:
                        name = rng.choice(WOMEN)
                    else:
                        name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
                    if kind in ("merchant", "wholesaler"):
                        name = f"{name.split()[0]} {rng.choice(['Store', 'Traders', 'Kiryana', 'Brothers'])}"
                    if name not in used:
                        used.add(name)
                        break
                opening = 0.0
                if rng.random() < (0.6 if agri else 0.3):
                    opening = float(rng.choice([1500, 2500, 4000, 6500]) * (8 if agri else 1))
                limit = 0.0
                if rng.random() < 0.35:
                    limit = max(float(rng.choice([10000, 15000, 25000]) * (6 if agri else 1)), opening * 2)
                c = await self.call("POST", "/api/customers", json={
                    "name": name, "phone": _phone(rng) if rng.random() < 0.85 else "",
                    "address": f"{rng.choice(streets)}, {s['city']}", "type": kind, "opening_balance": opening,
                    "credit_limit": limit})
                self.customers.append(dict(id=c["id"], name=name, kind=kind))

    # One day of trade --------------------------------------------------------
    async def day(self, day: _REAL_DATE, last_day: bool, payroll_month: Optional[str]) -> None:
        rng, s = self.rng, self.spec
        agri = s["kind"] == "agri"
        await self._attendance(day)
        if day.day == 1:
            _set_time(day, 10)
            await self.call("POST", "/api/cashbook/expenses", json={
                "category": "rent", "amount": s["rent"], "note": f"Dukaan ka kiraya {day:%B}", "override": True})
        if day.day == 6:
            _set_time(day, 11)
            await self.call("POST", "/api/cashbook/expenses", json={
                "category": "utilities", "amount": float(rng.randrange(6000, 18000, 100)),
                "note": "Bijli ka bill (WAPDA)", "override": True})
        if payroll_month and day.day == 2:
            await self._payroll(day, payroll_month)
        # Orders through the day; more on Friday/Saturday, agri busiest in the wheat sowing weeks
        factor = 1.25 if day.weekday() in (4, 5) else 1.0
        if agri and day.month == 11:
            factor *= 1.6
        n = max(1, int(rng.gauss(s["orders_a_day"] * factor, s["orders_a_day"] * 0.25)))
        for hour in sorted(rng.uniform(9.2, 21.5) for _ in range(n)):
            _set_time(day, hour)
            await self._order(agri)
        if rng.random() < 0.45:
            await self._khata_payment(day)
        if rng.random() < 0.5:
            _set_time(day, 20.5)
            await self.call("POST", "/api/cashbook/expenses", json={
                "category": "misc", "amount": float(rng.choice([150, 200, 250, 300, 400])),
                "note": rng.choice(["Chai pani", "Safai", "Shopper bags", "Rickshaw kiraya"]), "override": True})
        if day.weekday() == 0 or (not last_day and rng.random() < 0.12):
            await self._restock(day)
        if day.weekday() == 3 and rng.random() < 0.6:
            await self._pay_supplier(day)
        if rng.random() < 0.03 and self.orders:
            await self._return(day)

    async def _attendance(self, day: _REAL_DATE) -> None:
        _set_time(day, 9.1)
        for e in self.employees:
            if day.weekday() == e["off"]:
                status = "off"
            else:
                status = self.rng.choices(["present", "absent", "half_day", "leave"], [90, 4, 3, 3])[0]
            body = {"employee_id": e["id"], "date": day.isoformat(), "status": status}
            if status == "leave":
                body["leave_type"] = "casual"
            await self.call("POST", "/api/attendance", json=body)

    async def _order(self, agri: bool) -> None:
        rng = self.rng
        lines: Dict[str, float] = {}
        picks = rng.choices(self.products, [p["weight"] for p in self.products], k=rng.choice([1, 1, 2, 2, 3, 4]))
        for p in picks:
            lo, hi = p["qty"]
            q = rng.uniform(lo, hi)
            q = round(q * 2) / 2 if p["unit"] in ("kg", "litre") else max(1, round(q))
            if q > 0 and p["stock"] - lines.get(p["id"], 0) >= q:
                lines[p["id"]] = lines.get(p["id"], 0) + q
        if not lines:
            self.skipped += 1
            return
        cust = rng.choice(self.customers) if rng.random() < (0.85 if agri else 0.4) else None
        if cust:
            method = rng.choices(["credit", "partial", "cash", "jazzcash", "easypaisa"],
                                 [40, 25, 25, 6, 4] if agri else [30, 15, 40, 10, 5])[0]
        else:
            method = rng.choices(["cash", "jazzcash", "easypaisa", "bank"], [80, 10, 7, 3])[0]
        price = {p["id"]: p["sell"] for p in self.products}
        total = sum(price[pid] * q for pid, q in lines.items())
        body = {"line_items": [{"product_id": pid, "quantity": q} for pid, q in lines.items()],
                "payment_method": method, "customer_id": cust["id"] if cust else None}
        if method == "partial":
            body["amount_paid_now"] = float(max(10, round(total * rng.uniform(0.3, 0.7), -1)))
        r = await self.c.post("/api/orders", json=body, headers=self.h)
        if r.status_code != 200 and method in ("credit", "partial"):  # over the credit limit: pays cash instead
            body.update(payment_method="cash", amount_paid_now=0.0)
            r = await self.c.post("/api/orders", json=body, headers=self.h)
        if r.status_code != 200:
            self.skipped += 1
            return
        self.orders.append(r.json())
        for p in self.products:
            p["stock"] -= lines.get(p["id"], 0)

    async def _khata_payment(self, day: _REAL_DATE) -> None:
        custs = await self.call("GET", "/api/customers")
        owing = [c for c in custs if (c.get("balance_due") or 0) > 500]
        if not owing:
            return
        c = self.rng.choice(owing)
        amount = float(round(c["balance_due"] * self.rng.uniform(0.2, 0.6), -1))
        _set_time(day, self.rng.uniform(10, 20))
        await self.call("POST", "/api/customers/payments", json={
            "customer_id": c["id"], "amount": amount, "note": "Khata payment received",
            "payment_method": self.rng.choices(["cash", "jazzcash", "easypaisa"], [75, 15, 10])[0]})

    async def _restock(self, day: _REAL_DATE) -> None:
        _set_time(day, 12)
        by_sup: Dict[int, List[Dict[str, Any]]] = {}
        for p in self.products:
            # In the last days a few fast sellers are left low, so the restock list has something to show
            late = day.month == 12 and day.day >= 9 and p["weight"] >= 6 and self.rng.random() < 0.5
            if p["stock"] < p["low"] * 1.6 and not late:
                by_sup.setdefault(p["sup"], []).append(p)
        for sup, items in by_sup.items():
            lines = []
            for p in items:
                q = p["low"] * self.rng.uniform(4, 6) - p["stock"]
                q = round(q, 1) if p["unit"] in ("kg", "litre") else round(q)
                if q > 0:
                    lines.append({"product_id": p["id"], "quantity": q, "unit_cost": p["buy"]})
                    p["stock"] += q
            if not lines:
                continue
            total = sum(x["quantity"] * x["unit_cost"] for x in lines)
            paid = float(round(total * self.rng.choice([0, 0.5, 0.7, 1.0]), -2))
            await self.call("POST", "/api/suppliers/purchase-orders", json={
                "supplier_id": self.suppliers[sup], "line_items": lines, "amount_paid_now": min(paid, total),
                "date": day.isoformat(), "wallet": "cash"})

    async def _pay_supplier(self, day: _REAL_DATE) -> None:
        sups = await self.call("GET", "/api/suppliers")
        owed = [x for x in sups if (x.get("balance_due") or 0) > 1000]
        if not owed:
            return
        x = self.rng.choice(owed)
        _set_time(day, 16)
        await self.call("POST", f"/api/suppliers/{x['id']}/payments", ok=(200, 201, 400), json={
            "amount": float(round(x["balance_due"] * self.rng.uniform(0.3, 0.8), -2)), "wallet": "cash",
            "note": "Payment to supplier"})

    async def _return(self, day: _REAL_DATE) -> None:
        o = self.rng.choice(self.orders[-30:])
        li = o["line_items"][0]
        _set_time(day, self.rng.uniform(11, 19))
        await self.call("POST", f"/api/orders/{o['id']}/returns", ok=(200, 201, 400), json={
            "order_id": o["id"], "lines": [{"product_id": li["product_id"], "quantity": min(1, li["quantity"])}],
            "refund_wallet": "cash", "note": "Customer returned (kharab maal)"})

    async def _payroll(self, day: _REAL_DATE, month: str) -> None:
        _set_time(day, 18)
        run = await self.call("POST", "/api/payroll/generate", json={"month": month})
        await self.call("POST", f"/api/payroll/{run['id']}/finalize")
        await self.call("POST", f"/api/payroll/{run['id']}/pay", json={"wallet": "cash"})


def _phone(rng: random.Random) -> str:
    prefix = rng.choice(["00", "01", "02", "03", "05", "06", "07", "11", "12", "21", "33", "45"])
    return f"03{prefix}{rng.randrange(1000000, 9999999)}"


def _round(x: float) -> float:
    return float(round(x) if x < 100 else round(x / 5) * 5)


async def build(days: int = DAYS, today: Optional[_REAL_DATE] = None, seed: int = 2026,
                stores: Optional[List[Dict[str, Any]]] = None) -> List[Shop]:
    """Build every store in a fresh in-memory database and return them."""
    from app.database import set_mock_db
    set_mock_db(True)
    from httpx import AsyncClient, ASGITransport
    from app.main import app
    _install_clock()
    today = today or _REAL_DT.now(PKT).date()
    start = today - _dt.timedelta(days=days)
    rng = random.Random(seed)
    shops: List[Shop] = []
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://seed") as c:
            for spec in (STORES if stores is None else stores):
                shop = Shop(spec, c, random.Random(rng.random()))
                await shop.open(start)
                shops.append(shop)
            for i in range(1, days + 1):
                day = start + _dt.timedelta(days=i)
                month = (day.replace(day=1) - _dt.timedelta(days=1)).strftime("%Y-%m")
                pay_month = month if (day.replace(day=1) - _dt.timedelta(days=1)).replace(day=1) >= start else None
                for shop in shops:
                    await shop.day(day, i == days, pay_month)
    finally:
        _remove_clock()
    return shops


def records(shops: List[Shop]) -> Dict[str, List[Dict[str, Any]]]:
    """Every record of the seeded shops, by collection."""
    from app.database import get_raw_database
    ids = {s.shop_id for s in shops}
    raw = get_raw_database()
    out: Dict[str, List[Dict[str, Any]]] = {}
    for name, coll in raw.collections.items():
        docs = [d for d in coll.docs if d.get("shop_id") in ids or (name == "shops" and d.get("_id") in ids)]
        if docs:
            out[name] = [_plain(copy.deepcopy(d)) for d in docs]
    return out


def _plain(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    if type(v) is _SimDatetime:
        return _REAL_DT.fromisoformat(v.isoformat())
    return v


# ---------------------------------------------------------------------------
# Live database
# ---------------------------------------------------------------------------
def _live_db():
    from motor.motor_asyncio import AsyncIOMotorClient
    from app.config import settings
    if not settings.MONGO_URI or "localhost" in settings.MONGO_URI:
        raise SystemExit("MONGO_URI in .env does not point at a hosted database; nothing written.")
    return AsyncIOMotorClient(settings.MONGO_URI, serverSelectionTimeoutMS=20000)[settings.DATABASE_NAME]


async def to_atlas(data: Dict[str, List[Dict[str, Any]]]) -> None:
    db = _live_db()
    names = [u["username"] for u in data.get("users", [])]
    taken = [u["username"] async for u in db["users"].find({"username": {"$in": names}})]
    if taken:
        raise SystemExit(f"These logins already exist, nothing written: {taken}. Run --remove first.")
    if await db["shops"].count_documents({"seed": SEED_TAG}):
        raise SystemExit("Seeded stores are already there, nothing written. Run --remove first.")
    for name, docs in data.items():
        await db[name].insert_many(docs, ordered=True)
        print(f"  {name:22s} {len(docs):6d}")


async def remove() -> None:
    db = _live_db()
    ids = [s["_id"] async for s in db["shops"].find({"seed": SEED_TAG})]
    if not ids:
        print("No seeded stores found.")
        return
    for name in await db.list_collection_names():
        q = {"_id": {"$in": ids}} if name == "shops" else {"shop_id": {"$in": ids}}
        r = await db[name].delete_many(q)
        if r.deleted_count:
            print(f"  {name:22s} {r.deleted_count:6d} deleted")


def summary(shops: List[Shop], data: Dict[str, List[Dict[str, Any]]]) -> str:
    rows = []
    for s in shops:
        n = {k: sum(1 for d in v if d.get("shop_id") == s.shop_id) for k, v in data.items()}
        rows.append(f"{s.spec['name']:26s} {s.spec['city']:11s} products {n.get('products', 0):3d}  "
                    f"customers {n.get('customers', 0):3d}  suppliers {n.get('suppliers', 0):2d}  "
                    f"staff {n.get('employees', 0)}  orders {n.get('orders', 0):4d}  "
                    f"purchase orders {n.get('purchase_orders', 0):3d}  skipped {s.skipped}")
    total = sum(len(v) for v in data.values())
    return "\n".join(rows) + f"\n{total} records in {len(data)} collections: " + \
        ", ".join(f"{k} {len(v)}" for k, v in sorted(data.items()))


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--to-atlas", action="store_true", help="copy the stores to the database in MONGO_URI")
    ap.add_argument("--remove", action="store_true", help="delete the seeded stores from that database")
    ap.add_argument("--days", type=int, default=DAYS)
    args = ap.parse_args()
    if args.remove:
        await remove()
        return
    shops = await build(args.days)
    data = records(shops)
    print(summary(shops, data))
    with open(LOGINS_FILE, "w", encoding="utf-8") as f:
        f.write(f"Smart Khata demo stores (seed tag {SEED_TAG}). Do not commit.\n\n")
        f.write("\n".join(line for s in shops for line in s.logins) + "\n")
    print(f"Logins written to {LOGINS_FILE}")
    if args.to_atlas:
        print("Copying to the live database ...")
        await to_atlas(data)
        print("Done.")


if __name__ == "__main__":
    asyncio.run(main())
