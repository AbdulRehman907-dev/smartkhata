"""End-to-end acceptance test against a RUNNING Smart Khata backend.

    py -3.13 scripts/acceptance_test.py                       # http://127.0.0.1:8000
    py -3.13 scripts/acceptance_test.py --base https://...    # deployed backend

Covers the test cases of SDD Table 9.1 (TC-01 ... TC-22) and the remaining
functional and non-functional requirements of the SRS over real HTTP. Each run
creates two new shops, so it never touches existing data. Results are printed
and written to scripts/acceptance_results.json.
TC-23 (usability session with shopkeepers) is manual and only listed.
"""
import argparse
import base64
import hashlib
import json
import random
import statistics
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

ap = argparse.ArgumentParser()
ap.add_argument("--base", default="http://127.0.0.1:8000")
ap.add_argument("--quick", action="store_true", help="skip the performance tests")
args = ap.parse_args()
BASE = args.base.rstrip("/")
API = BASE + "/api"
C = httpx.Client(timeout=60)
RUN = uuid.uuid4().hex[:6]
RESULTS = []
TODAY_PK = (datetime.now(timezone.utc) + timedelta(hours=5)).strftime("%Y-%m-%d")


def pk_day(ts: str) -> str:
    """The Pakistan day of a saved timestamp. Reports count the shop's days, which start at 19:00 UTC."""
    dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return (dt.astimezone(timezone.utc) + timedelta(hours=5)).strftime("%Y-%m-%d")


def check(tc, req, name, ok, detail=""):
    RESULTS.append({"tc": tc, "requirement": req, "check": name, "passed": bool(ok), "detail": str(detail)[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {tc:6s} {req:14s} {name}" + (f"  ({detail})" if (detail and not ok) else ""))


def H(tok):
    return {"Authorization": f"Bearer {tok}"}


def post(path, body=None, tok=None):
    return C.post(API + path, json=body if body is not None else {}, headers=H(tok) if tok else {})


def get(path, tok=None):
    return C.get(API + path, headers=H(tok) if tok else {})


def put(path, body, tok):
    return C.put(API + path, json=body, headers=H(tok))


def register(name):
    r = post("/auth/register", {"username": f"{name}_{RUN}", "password": "password123", "name": name.title(), "store_name": f"{name.title()} Store"})
    assert r.status_code == 200, r.text
    return r.json()


def stock(tok, pid):
    return get(f"/products/{pid}", tok).json()["current_stock"]


def balance(tok, cid):
    return get(f"/customers/{cid}", tok).json()["balance_due"]


def jwt_claims(tok):
    part = tok.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


print(f"Smart Khata acceptance test against {BASE}  (run {RUN})\n")
assert C.get(BASE + "/").status_code == 200, "backend not reachable"

# ───────────────────────── FR-01 Authentication & roles ─────────────────────────
owner = register("owner")
O = owner["access_token"]
claims = jwt_claims(O)
check("TC-01", "FR-01", "Register creates shop + owner; token carries role and shop",
      owner["role"] == "owner" and claims.get("shop_id") and claims.get("role") == "owner", claims)
check("TC-01", "FR-01/5.2", "Token expires after 24 hours", abs((claims["exp"] - time.time()) - 86400) < 300)
check("TC-01", "FR-01", "Registration cannot create an employee account",
      post("/auth/register", {"username": f"x_{RUN}", "password": "password123", "name": "X", "role": "employee"}).status_code == 400)
check("TC-01", "FR-01", "Passwords shorter than 8 characters refused",
      post("/auth/register", {"username": f"y_{RUN}", "password": "short", "name": "Y"}).status_code == 400)
check("TC-01", "FR-01", "Duplicate username refused",
      post("/auth/register", {"username": f"owner_{RUN}", "password": "password123", "name": "Z"}).status_code == 400)
lock_user = register("lockme")
codes = [post("/auth/login", {"username": f"lockme_{RUN}", "password": "wrong-password"}).status_code for _ in range(5)]
after = post("/auth/login", {"username": f"lockme_{RUN}", "password": "password123"}).status_code
check("TC-01", "FR-01/5.2", "Five wrong passwords lock the account (HTTP 423)", codes == [401] * 5 and after == 423, (codes, after))
check("TC-01", "FR-01", "Tampered token rejected (401)", get("/products", "abc.def.ghi").status_code == 401)
check("TC-01", "FR-01", "Missing token rejected (401)", C.get(API + "/products").status_code == 401)

other = register("othershop")
X = other["access_token"]

# ───────────────────────── FR-02 Inventory, suppliers, purchases ─────────────────
def add_product(tok, name, stock_qty, price=100.0, buy=80.0, thr=5.0):
    r = post("/products", {"name": name, "urdu_name": name, "category": "Grocery", "unit": "kg",
                           "buying_price": buy, "selling_price": price, "current_stock": stock_qty,
                           "low_stock_threshold": thr}, tok)
    assert r.status_code == 200, r.text
    return r.json()

rice = add_product(O, "Basmati Rice", 10, price=100, buy=80)
sugar = add_product(O, "Sugar", 20, price=150, buy=130)
sup = post("/suppliers", {"name": "Farooq Traders", "phone": "0300"}, O).json()
r = post("/suppliers/purchase-orders", {"supplier_id": sup["id"], "amount_paid_now": 3000, "wallet": "cash",
                                         "line_items": [{"product_id": rice["id"], "quantity": 50, "unit_cost": 100}]}, O)
s_after = get(f"/suppliers/{sup['id']}", O).json()
check("TC-03", "FR-02", "Purchase: stock +50, buying price 100, supplier balance +2000",
      r.status_code == 200 and stock(O, rice["id"]) == 60 and get(f"/products/{rice['id']}", O).json()["buying_price"] == 100
      and s_after["balance_owed"] == 2000, (r.status_code, s_after))
exp = [e for e in get("/cashbook/expenses", O).json() if e["category"] == "supplier_payment"]
check("TC-03", "FR-02/FR-08", "Purchase payment posted to the cash book (3000)", len(exp) == 1 and exp[0]["amount"] == 3000)
check("TC-04", "FR-02", "Stock correction below zero rejected",
      post("/products/adjust-stock", {"product_id": rice["id"], "quantity_change": -1000, "reason": "x"}, O).status_code == 400)
check("TC-04", "FR-02", "Supplier payment above balance owed rejected",
      post(f"/suppliers/{sup['id']}/payments", {"amount": 5000, "wallet": "cash"}, O).status_code == 400)
r = post(f"/suppliers/{sup['id']}/payments", {"amount": 1500, "wallet": "bank"}, O)
check("FR-02", "FR-02", "Supplier payment reduces balance (2000 -> 500) and records history",
      r.status_code == 200 and get(f"/suppliers/{sup['id']}", O).json()["balance_owed"] == 500
      and len(get(f"/suppliers/{sup['id']}/history", O).json()) == 2, r.text)
bad_po = post("/suppliers/purchase-orders", {"supplier_id": sup["id"], "amount_paid_now": 0,
              "line_items": [{"product_id": rice["id"], "quantity": 5, "unit_cost": 70},
                             {"product_id": "missing", "quantity": 1, "unit_cost": 1}]}, O)
check("FR-02", "FR-02/SDD 3.1", "Purchase with an invalid line changes nothing (transaction)",
      bad_po.status_code == 400 and stock(O, rice["id"]) == 60)
check("FR-02", "FR-02", "Purchase validation: amount paid above total refused",
      post("/suppliers/purchase-orders", {"supplier_id": sup["id"], "amount_paid_now": 99999,
           "line_items": [{"product_id": rice["id"], "quantity": 1, "unit_cost": 10}]}, O).status_code == 400)

# ───────────────────────── FR-15 Employees + employee token ──────────────────────
emp = post("/employees", {"name": "Bilal Cashier", "role_title": "Cashier", "salary_type": "monthly", "salary_rate": 30000,
                          "phone": "0300", "casual_leave_quota": 2, "sick_leave_quota": 1,
                          "create_login": True, "username": f"bilal_{RUN}", "password": "password123"}, O).json()
E = post("/auth/login", {"username": f"bilal_{RUN}", "password": "password123"}).json()["access_token"]
check("FR-15", "FR-15", "Owner creates employee with login; employee can log in", jwt_claims(E).get("role") == "employee")

# ───────────────────────── FR-01 / 5.2 role enforcement & tenant isolation ──────
cust = post("/customers", {"name": "Muhammad Ali", "phone": "03119876543", "credit_limit": 1000}, O).json()
owner_only = [("get", "/suppliers"), ("get", f"/customers/{cust['id']}"), ("get", f"/customers/{cust['id']}/history"),
              ("post", "/customers/payments"), ("post", "/products"), ("get", "/reports/dashboard"),
              ("get", "/reports/summary?start_date=2026-01-01&end_date=2026-12-31"), ("get", "/forecast"),
              ("get", "/cashbook/ledger"), ("post", "/cashbook/expenses"), ("post", "/cashbook/transfers"),
              ("get", "/payroll"), ("post", "/payroll/generate"), ("get", "/employees"), ("get", "/backup/export"),
              ("post", "/backup/import"), ("post", f"/suppliers/{sup['id']}/payments"), ("get", "/ai/feedback")]
denied = []
for m, path in owner_only:
    code = (get(path, E) if m == "get" else post(path, {}, E)).status_code
    if code != 403:
        denied.append((path, code))
check("TC-02", "FR-01/5.2", f"Employee refused all {len(owner_only)} owner-only endpoints (403)", not denied, denied)
iso = []
for path in [f"/products/{rice['id']}", f"/customers/{cust['id']}", f"/suppliers/{sup['id']}",
             f"/employees/{emp['id']}", f"/customers/{cust['id']}/history"]:
    code = get(path, X).status_code
    if code != 404:
        iso.append((path, code))
check("TC-02", "5.2 tenant", "Another shop's records are 'not found' (404)", not iso, iso)
check("TC-02", "5.2 tenant", "Another shop's lists are empty",
      get("/products", X).json() == [] and get("/customers", X).json() == [] and get("/orders", X).json() == [])
check("TC-02", "5.2 tenant", "Cannot change another shop's customer",
      put(f"/customers/{cust['id']}", {"name": "Hacked"}, X).status_code == 404 and get(f"/customers/{cust['id']}", O).json()["name"] == "Muhammad Ali")

# ───────────────────────── FR-03 Orders / POS ─────────────────────────
r = post("/orders", {"line_items": [{"product_id": sugar["id"], "quantity": 2}], "payment_method": "credit",
                     "customer_id": cust["id"]}, E)
o1 = r.json()
check("TC-05", "FR-03", "Employee credit sale: stock -2, khata +300, no cash income",
      r.status_code == 200 and stock(O, sugar["id"]) == 18 and balance(O, cust["id"]) == 300 and o1["amount_paid_now"] == 0, r.text[:200])
check("TC-05", "FR-03", "Employee cannot see customer balances",
      all(c["balance_due"] == 0 for c in get("/customers", E).json()))
check("TC-05", "FR-03", "Sequential invoice numbers per shop", o1.get("invoice_no") == 1)
cid = f"dup-{RUN}"
a = post("/orders", {"line_items": [{"product_id": rice["id"], "quantity": 1}], "payment_method": "cash", "client_id": cid}, O)
b = post("/orders", {"line_items": [{"product_id": rice["id"], "quantity": 1}], "payment_method": "cash", "client_id": cid}, O)
check("TC-06", "FR-03", "Same client_id never creates a second order", a.json()["id"] == b.json()["id"] and stock(O, rice["id"]) == 59)
check("TC-06", "FR-03", "Quantity above stock rejected",
      post("/orders", {"line_items": [{"product_id": rice["id"], "quantity": 9999}], "payment_method": "cash"}, O).status_code == 400)
check("FR-03", "FR-03", "Credit sale without customer rejected",
      post("/orders", {"line_items": [{"product_id": rice["id"], "quantity": 1}], "payment_method": "credit"}, O).status_code == 400)
check("FR-03", "FR-03/UC-03", "Credit limit: employee refused beyond limit",
      post("/orders", {"line_items": [{"product_id": sugar["id"], "quantity": 6}], "payment_method": "credit", "customer_id": cust["id"]}, E).status_code == 400)
check("FR-03", "FR-03/UC-03", "Partial payment 0 rejected; valid partial splits khata/wallet",
      post("/orders", {"line_items": [{"product_id": rice["id"], "quantity": 1}], "payment_method": "partial", "amount_paid_now": 0, "customer_id": cust["id"]}, O).status_code == 400
      and post("/orders", {"line_items": [{"product_id": rice["id"], "quantity": 2}], "payment_method": "partial", "amount_paid_now": 50,
               "wallet": "easypaisa", "customer_id": cust["id"]}, O).json()["amount_added_to_khata"] == 150)
check("FR-03", "FR-03", "Employee sees only own orders", len(get("/orders", E).json()) == 1)
check("FR-03", "FR-03", "Discount above subtotal rejected",
      post("/orders", {"line_items": [{"product_id": rice["id"], "quantity": 1}], "discount": 500, "payment_method": "cash"}, O).status_code == 400)

# ───────────────────────── FR-04 Khata + returns ─────────────────────────
bal0 = balance(O, cust["id"])  # 450
r = post("/customers/payments", {"customer_id": cust["id"], "amount": 200, "payment_method": "jazzcash", "client_id": f"kp-{RUN}"}, O)
r2 = post("/customers/payments", {"customer_id": cust["id"], "amount": 200, "payment_method": "jazzcash", "client_id": f"kp-{RUN}"}, O)
check("FR-04", "FR-04", "Khata payment reduces balance once (duplicate ignored)", r.status_code == 200 and balance(O, cust["id"]) == bal0 - 200, (bal0, balance(O, cust["id"])))
over = post("/customers/payments", {"customer_id": cust["id"], "amount": 1000, "payment_method": "cash"}, O)
check("TC-08", "FR-04", "Payment above balance kept as an advance (negative balance)", over.status_code == 200 and balance(O, cust["id"]) < 0)
check("FR-04", "FR-04", "Payment amount <= 0 rejected", post("/customers/payments", {"customer_id": cust["id"], "amount": 0}, O).status_code == 400)
cust2 = post("/customers", {"name": "Tariq Mahmood", "phone": "0300"}, O).json()
order = post("/orders", {"line_items": [{"product_id": sugar["id"], "quantity": 4}], "discount": 60,
                         "payment_method": "credit", "customer_id": cust2["id"]}, O).json()   # 600 - 60 = 540
post("/customers/payments", {"customer_id": cust2["id"], "amount": 400, "payment_method": "cash"}, O)  # balance 140
s_before = stock(O, sugar["id"])
ret = post(f"/orders/{order['id']}/returns", {"order_id": order["id"], "lines": [{"product_id": sugar["id"], "quantity": 2}],
                                              "refund_wallet": "cash", "client_id": f"rt-{RUN}"}, O)
rb = ret.json()
check("TC-07", "FR-03/FR-04", "Return: value 270 (after 10% discount) -> 140 off khata, 130 refunded, stock +2",
      ret.status_code == 200 and rb["total_value"] == 270 and rb["credit_adjustment"] == 140 and rb["cash_refund"] == 130
      and stock(O, sugar["id"]) == s_before + 2 and balance(O, cust2["id"]) == 0, rb)
check("TC-07", "FR-03", "Return beyond remaining quantity rejected",
      post(f"/orders/{order['id']}/returns", {"order_id": order["id"], "lines": [{"product_id": sugar["id"], "quantity": 3}]}, O).status_code == 400)
check("TC-07", "FR-03", "Same return client_id never applied twice",
      post(f"/orders/{order['id']}/returns", {"order_id": order["id"], "lines": [{"product_id": sugar["id"], "quantity": 2}], "client_id": f"rt-{RUN}"}, O).status_code == 200
      and stock(O, sugar["id"]) == s_before + 2)
check("FR-04", "FR-04", "Returns are owner-only",
      post(f"/orders/{order['id']}/returns", {"order_id": order["id"], "lines": [{"product_id": sugar["id"], "quantity": 1}]}, E).status_code == 403)
hist = get(f"/customers/{cust2['id']}/history", O).json()
check("FR-04", "FR-04", "Khata history shows credit sale, payment and return",
      {h["type"] for h in hist} >= {"sale_credit", "payment_received", "return"}, [h["type"] for h in hist])

# ───────────────────────── FR-05 / FR-14 Voice ─────────────────────────
pv = post("/ai/intent", {"text": "Muhammad Ali ne paanch sau JazzCash se diye"}, O).json()
b_before = balance(O, cust["id"])
check("TC-09", "FR-05", "Voice payment returns confirmation + token; nothing saved yet",
      pv["intent"] == "record_payment" and pv["needs_confirmation"] and pv.get("action_token") and balance(O, cust["id"]) == b_before, pv.get("reply"))
cf = post("/ai/confirm", {"action_token": pv["action_token"]}, O)
check("TC-09", "FR-05", "Confirmed within 60 s -> executed (balance -500)", cf.status_code == 200 and balance(O, cust["id"]) == b_before - 500, cf.text[:150])
check("TC-09", "FR-05", "Same confirmation cannot be used twice (409)", post("/ai/confirm", {"action_token": pv["action_token"]}, O).status_code == 409)
check("TC-09", "FR-05", "Another shop cannot use the confirmation (403)",
      post("/ai/confirm", {"action_token": post("/ai/intent", {"text": "Muhammad Ali ne 100 rupay diye"}, O).json()["action_token"]}, X).status_code == 403)
check("TC-09", "FR-05", "Normal login token is not accepted as a confirmation (410)", post("/ai/confirm", {"action_token": O}, O).status_code == 410)
for text in ("aaj ki sale kitni hui", "Muhammad Ali ka hisaab dikhao", "Bijli ka bill 2000 rupay cash"):
    rr = post("/ai/intent", {"text": text}, E).json()
    check("TC-10", "FR-05", f"Employee voice refused: '{text}'", rr.get("refused") is True and not rr.get("action_token"), rr.get("intent"))
rr = post("/ai/intent", {"text": "chawal ka stock kitna hai"}, E).json()
check("TC-10", "FR-05", "Employee voice allowed: stock check", rr["intent"] == "check_stock" and not rr.get("refused"))
rr = post("/ai/intent", {"text": "kal barish hogi kya"}, O).json()
check("TC-10", "FR-05", "Out-of-scope command -> unknown (asked to rephrase)", rr["intent"] == "unknown")
s0 = stock(O, rice["id"])
for _ in range(2):
    p2 = post("/ai/intent", {"text": "2 kilo chawal becho"}, O).json()
    post("/ai/confirm", {"action_token": p2["action_token"]}, O)
check("FR-05", "FR-05", "Two confirmed voice sales create two orders (none dropped)", stock(O, rice["id"]) == s0 - 4)
cases = {
    "Usman ko teen kilo aata udhaar likh do": "create_order", "علی کا کھاتہ کتنا ہے": "check_balance",
    "Kamran aaj nahi aaya": "mark_attendance", "is mahine kitna kamaya": "run_report", "aakhri raseed bhej do": "generate_bill",
    "Farooq Traders ko 10000 de diye": "supplier_payment", "500 ka note diya 320 ka bill": "calculate_change",
    "bhai zara dekhna cheeni kitni reh gayi hai": "check_stock", "chawal ka rate kya hai": "check_price",
    "kya maal mangwana hai": "restock_list",
}
wrong = {t: post("/ai/intent", {"text": t}, O).json()["intent"] for t in cases}
wrong = {t: i for t, i in wrong.items() if i != cases[t]}
check("TC-11", "FR-14", f"Intent model: {len(cases) - len(wrong)}/{len(cases)} fresh sentences correct", len(wrong) <= 1, wrong)
amt = post("/ai/intent", {"text": "Tariq Mahmood ne panj sau rupay diye"}, O).json()
check("TC-11", "FR-14", "Entity extraction: 'panj sau' -> 500, customer matched",
      amt["entities"].get("amount") == 500 and "Tariq" in str(amt["entities"].get("person")), amt["entities"])
cv = Path(__file__).resolve().parents[1] / "ml" / "intent_dataset" / "data" / "cross_validation.json"
if cv.exists():
    acc = json.loads(cv.read_text())["accuracy"][0]
    check("TC-11", "FR-14", f"Held-out-pattern accuracy {acc:.1%} (target >= 85%)", acc >= 0.85)
bill = post("/ai/intent", {"text": "aakhri bill bhejo"}, O).json()
check("FR-05", "Table 4.16", "generate_bill returns the latest order", bill["intent"] == "generate_bill" and bill["entities"].get("order_id"))

# ───────────────────────── FR-06 Attendance & leave ─────────────────────────
helper = post("/employees", {"name": "Zahid Helper", "role_title": "Helper", "salary_type": "daily", "salary_rate": 1000, "phone": "0300"}, O).json()
yesterday = (datetime.strptime(TODAY_PK, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
ok_self = post("/attendance", {"employee_id": emp["id"], "date": TODAY_PK, "status": "present"}, E).status_code == 200
bad = [post("/attendance", b, E).status_code for b in (
    {"employee_id": helper["id"], "date": TODAY_PK, "status": "present"},
    {"employee_id": emp["id"], "date": yesterday, "status": "present"},
    {"employee_id": emp["id"], "date": TODAY_PK, "status": "absent"})]
check("TC-12", "FR-06", "Employee: only self, today, present", ok_self and bad == [403, 403, 403], bad)
post("/attendance", {"employee_id": emp["id"], "date": TODAY_PK, "status": "half_day"}, O)
post("/attendance", {"employee_id": emp["id"], "date": TODAY_PK, "status": "present"}, E)
day = get(f"/attendance?date={TODAY_PK}", O).json()
check("TC-12", "FR-06", "Owner's entry wins over employee's", next(d for d in day if d["employee_id"] == emp["id"])["status"] == "half_day")
check("TC-12", "FR-06", "Invalid status rejected", post("/attendance", {"employee_id": emp["id"], "date": TODAY_PK, "status": "maybe"}, O).status_code == 400)
lv = post(f"/employees/{emp['id']}/leave-requests", {"employee_id": emp["id"], "leave_type": "casual",
          "start_date": "2026-06-01", "end_date": "2026-06-03", "reason": "Wedding"}, O).json()
check("TC-12", "FR-06", "Leave beyond quota is unpaid (quota 2: 2 paid, 1 unpaid)", lv.get("paid_days") == 2 and lv.get("unpaid_days") == 1, lv)

# ───────────────────────── FR-07 Payroll ─────────────────────────
pemp = post("/employees", {"name": "Kamran Monthly", "role_title": "Helper", "salary_type": "monthly", "salary_rate": 30000, "phone": "0300"}, O).json()
month = "2026-09"  # 30 days
for d in range(1, 31):
    status = "absent" if d in (1, 2) else ("half_day" if d == 3 else ("off" if d > 20 else "present"))
    post("/attendance", {"employee_id": pemp["id"], "date": f"{month}-{d:02d}", "status": status}, O)
run = post("/payroll/generate", {"month": month}, O).json()
line = next(l for l in run["lines"] if l["employee_id"] == pemp["id"])
check("TC-13", "FR-07", "Monthly 30,000, 2 absent + 1 half day -> 27,500", line["calculated_salary"] == 27500, line["calculated_salary"])
check("TC-13", "FR-07", "Paying before finalizing refused", post(f"/payroll/{run['id']}/pay", {}, O).status_code == 409)
fin = post(f"/payroll/{run['id']}/finalize", {}, O)
check("TC-13", "FR-07", "Finalize refused while other employees have unmarked days", fin.status_code == 409)
for e_id in [e["id"] for e in get("/employees", O).json() if e["active"] and e["id"] != pemp["id"]]:
    for d in range(1, 31):
        post("/attendance", {"employee_id": e_id, "date": f"{month}-{d:02d}", "status": "off"}, O)
fin = post(f"/payroll/{run['id']}/finalize", {}, O)
check("TC-13", "FR-07", "Finalize succeeds once every day is marked", fin.status_code == 200 and fin.json()["status"] == "finalized", fin.text[:120])
check("TC-13", "FR-06/FR-07", "Attendance of a finalized month cannot change",
      post("/attendance", {"employee_id": pemp["id"], "date": f"{month}-05", "status": "absent"}, O).status_code == 400)
paid = post(f"/payroll/{run['id']}/pay", {"wallet": "cash"}, O)
salary_exp = [e for e in get("/cashbook/expenses", O).json() if e["category"] == "salary"]
check("TC-13", "FR-07", "Paying posts the salary expense to the cash book",
      paid.status_code == 200 and paid.json()["status"] == "paid" and len(salary_exp) == 1 and salary_exp[0]["amount"] == paid.json()["total_payout"])
check("TC-13", "FR-07", "Paid month cannot be reopened", post(f"/payroll/{run['id']}/reopen", {}, O).status_code == 409)

# ───────────────────────── FR-08 Cash book ─────────────────────────
led = get("/cashbook/ledger", O).json()
cash = led["wallet_balances"]["cash"]
r = post("/cashbook/expenses", {"category": "utilities", "amount": cash + 100000, "payment_method": "cash", "note": "Bijli"}, O)
check("TC-14", "FR-08", "Expense above wallet balance refused (409)", r.status_code == 409)
r = post("/cashbook/expenses", {"category": "utilities", "amount": 500, "payment_method": "cash", "note": "Bijli", "override": True}, O)
check("TC-14", "FR-08", "Owner override records it", r.status_code == 200)
before = get("/cashbook/ledger", O).json()
post("/orders", {"line_items": [{"product_id": rice["id"], "quantity": 5}], "payment_method": "cash"}, O)
mid = get("/cashbook/ledger", O).json()
t = post("/cashbook/transfers", {"from_wallet": "jazzcash", "to_wallet": "bank", "amount": 100}, O)
after_t = get("/cashbook/ledger", O).json()
check("TC-14", "FR-08", "Transfer: linked pair, total unchanged",
      t.status_code == 200 and after_t["running_balance"] == mid["running_balance"]
      and after_t["wallet_balances"]["bank"] == mid["wallet_balances"]["bank"] + 100
      and after_t["wallet_balances"]["jazzcash"] == mid["wallet_balances"]["jazzcash"] - 100, t.text[:150])
check("TC-14", "FR-08", "Transfer larger than the source wallet refused",
      post("/cashbook/transfers", {"from_wallet": "easypaisa", "to_wallet": "cash", "amount": 10**7}, O).status_code == 409)
check("TC-14", "FR-08", "Wallet balances calculated per wallet (cash, jazzcash, easypaisa, bank)",
      set(after_t["wallet_balances"]) >= {"cash", "jazzcash", "easypaisa", "bank"})
check("FR-08", "FR-08", "Expense amount <= 0 rejected",
      post("/cashbook/expenses", {"category": "rent", "amount": 0, "payment_method": "cash", "note": "x"}, O).status_code == 400)

# ───────────────────────── FR-09 PDF invoice ─────────────────────────
pdf = C.get(f"{API}/invoice/{o1['id']}/pdf", headers=H(O))
check("TC-15", "FR-09", "PDF invoice generated", pdf.status_code == 200 and pdf.content[:4] == b"%PDF", pdf.status_code)
check("TC-15", "FR-09", "Other shop's invoice not found", C.get(f"{API}/invoice/{o1['id']}/pdf", headers=H(X)).status_code == 404)
check("TC-15", "FR-09", "Employee can get own order's invoice", C.get(f"{API}/invoice/{o1['id']}/pdf", headers=H(E)).status_code == 200)

# ───────────────────────── FR-10 Reports ─────────────────────────
# The Pakistan days this run covers: a run near midnight Pakistan time spans two of them. (Asking for the UTC
# date made TC-16 fail for every run between 00:00 and 05:00 Pakistan time, as on 8 Dec 2026 at 00:00.)
REPORT_DAYS = (TODAY_PK, (datetime.now(timezone.utc) + timedelta(hours=5)).strftime("%Y-%m-%d"))
def in_report(ts): return REPORT_DAYS[0] <= pk_day(ts) <= REPORT_DAYS[1]
rep = get(f"/reports/summary?start_date={REPORT_DAYS[0]}&end_date={REPORT_DAYS[1]}", O).json()
orders_today = get("/orders", O).json()
gross_sales = sum(o["total_amount"] for o in orders_today if in_report(o["created_at"]))
check("TC-16", "FR-10", "Revenue net of returns (sales - 270 returned)", abs(rep["total_revenue"] - (gross_sales - 270)) < 0.01, (rep["total_revenue"], gross_sales))
check("TC-16", "FR-10", "Gross profit = revenue - COGS; net = gross - expenses",
      abs(rep["gross_profit"] - (rep["total_revenue"] - rep["cost_of_goods_sold"])) < 0.01
      and abs(rep["net_profit"] - (rep["gross_profit"] - rep["total_expenses"])) < 0.01)
salaries = sum(e["amount"] for e in get("/cashbook/expenses", O).json() if e["category"] == "salary" and in_report(e["date"]))
check("TC-16", "FR-10", "Expenses = utilities 500 + salaries paid; purchases, supplier payments, transfers excluded",
      abs(rep["total_expenses"] - (500 + salaries)) < 0.01, (rep["total_expenses"], salaries))
dash = get("/reports/dashboard", O).json()
check("TC-16", "FR-10", "Dashboard has revenue, profit, cash, khata, low stock",
      all(k in dash for k in ("today_revenue", "today_profit", "cash_collected", "pending_khata_total", "low_stock_count")))

# ───────────────────────── FR-11 Forecast ─────────────────────────
fc = get("/forecast", O).json()["forecasts"]
f_rice = next(f for f in fc if f["product_id"] == rice["id"])
check("TC-17", "FR-11", "New product (< 7 days) uses threshold rule only", f_rice["method_used"] == "threshold_rule")
check("TC-17", "FR-11", "Reorder = ceil(predicted + threshold - stock), never negative",
      all(f["suggested_reorder_qty"] >= 0 for f in fc) and all(
          (not f["needs_restock"]) or abs(f["suggested_reorder_qty"] - max(0, -(-(f["predicted_7day_demand"] + f["low_stock_threshold"] - f["current_stock"]) // 1))) <= 1
          for f in fc))
rec = get("/restock/recommendations", O).json()
check("TC-17", "FR-11", "Restock list ordered most urgent first", rec["recommendations"] and rec["recommendations"][0]["needs_restock"] == any(r["needs_restock"] for r in rec["recommendations"]))

# ───────────────────────── FR-12 Backup ─────────────────────────
bk = get("/backup/export", O).json()
blob = json.dumps(bk)
counts = {k: len(v) for k, v in bk.items() if isinstance(v, list)}
check("TC-18", "FR-12", "Backup contains all shop data incl. payments, returns, payroll",
      counts.get("customer_payments", 0) > 0 and counts.get("returns", 0) > 0 and counts.get("payroll_runs", 0) > 0 and counts.get("purchase_orders", 0) > 0, counts)
check("TC-18", "FR-12/5.2", "Backup contains no passwords, hashes or tokens",
      "hashed_password" not in blob and "password" not in blob.lower() and O not in blob)
imp = post("/backup/import", bk, O)
check("TC-18", "FR-12/5.3", "Export -> import into same shop restores 100% of records",
      imp.status_code == 200 and all(imp.json()["counts"].get(k) == v for k, v in counts.items() if k in imp.json()["counts"]), imp.text[:200])
check("TC-18", "FR-12", "Backup from another shop rejected", post("/backup/import", bk, X).status_code == 400)
tampered = json.loads(blob)
tampered["products"][0]["selling_price"] = 1
check("TC-18", "FR-12", "Edited backup rejected (checksum)", post("/backup/import", tampered, O).status_code == 400)

# ───────────────────────── FR-13 Offline sync ─────────────────────────
sync_prod = add_product(O, "Sync Test Item", 1000, price=10, buy=5, thr=1)
queue, applied_ids, lost_responses = [], set(), 0
rng = random.Random(7)
for rnd in range(100):
    queue += [{"line_items": [{"product_id": sync_prod["id"], "quantity": 1}], "payment_method": "cash",
               "client_id": f"s{RUN}-{rnd}-{k}"} for k in range(rng.randint(0, 3))]
    if not queue:
        continue
    resp = post("/sync/push", {"orders": queue[:100]}, O)
    if rng.random() < 0.3:          # connection dropped: the phone never sees the answer and retries later
        lost_responses += 1
        continue
    for res in resp.json()["results"]:
        if res["status"] in ("success", "duplicate"):
            applied_ids.add(res["client_id"])
    queue = [q for q in queue if q["client_id"] not in applied_ids]
while queue:
    for res in post("/sync/push", {"orders": queue[:100]}, O).json()["results"]:
        applied_ids.add(res["client_id"])
    queue = [q for q in queue if q["client_id"] not in applied_ids]
server_orders = [o for o in C.get(API + "/orders", headers=H(O), params={}).json()]
sold = 1000 - stock(O, sync_prod["id"])
check("TC-19", "FR-13/5.3", f"100 sync runs ({lost_responses} dropped responses): no loss, no duplicates",
      sold == len(applied_ids), (sold, len(applied_ids)))
res = post("/sync/push", {"khata_payments": [{"customer_id": "nope", "amount": 5, "client_id": f"bad-{RUN}"}]}, O).json()["results"][0]
check("TC-19", "FR-13", "Rejected record reported as failed with a reason", res["status"] == "failed" and res["message"])
res = post("/sync/push", {"expenses": [{"category": "rent", "amount": 5, "note": "x", "client_id": f"e-{RUN}"}]}, E).json()["results"][0]
check("TC-19", "FR-13", "Employee cannot sync owner-only records", res["status"] == "failed")
pull = get("/sync/pull", E).json()
check("FR-13", "FR-13/2.4", "Sync pull for employees hides customer balances", all(c.get("balance_due", 0) == 0 for c in pull.get("customers", [])))

# ───────────────────────── FR-15 Employee management ─────────────────────────
check("TC-20", "FR-15", "Edit employee details", put(f"/employees/{emp['id']}", {"salary_rate": 32000}, O).json()["salary_rate"] == 32000)
post(f"/employees/{emp['id']}/deactivate", {}, O)
check("TC-20", "FR-15", "Deactivated employee: session refused + login refused",
      get("/products", E).status_code == 403 and post("/auth/login", {"username": f"bilal_{RUN}", "password": "password123"}).status_code == 403)
post(f"/employees/{emp['id']}/activate", {}, O)
post(f"/employees/{emp['id']}/login", {"password": "newpassword9"}, O)
check("TC-20", "FR-15", "Reactivate + reset password works",
      post("/auth/login", {"username": f"bilal_{RUN}", "password": "newpassword9"}).status_code == 200)

# ───────────────────────── FR-16 App update ─────────────────────────
v = get("/app/version").json()
if v.get("sha256"):
    dl = C.get(BASE + v["download_url"])
    check("TC-21", "FR-16", "APK checksum published and matches the download",
          dl.status_code == 200 and hashlib.sha256(dl.content).hexdigest() == v["sha256"])
else:
    check("TC-21", "FR-16", "APK checksum published (no APK on this server: build one first)", False, "no APK found on server")

# ───────────────────────── NFR 5.1 Performance ─────────────────────────
if not args.quick:
    perf = register("perfshop")
    P = perf["access_token"]
    t0 = time.perf_counter()
    with ThreadPoolExecutor(20) as pool:
        list(pool.map(lambda i: post("/products", {"name": f"Item {i}", "category": "G", "unit": "kg", "buying_price": 5,
                                                    "selling_price": 10, "current_stock": 100000}, P), range(1000)))
    prods = get("/products", P).json()
    check("TC-22", "5.1", f"Catalogue of 1,000 products created ({time.perf_counter() - t0:.0f} s)", len(prods) >= 1000, len(prods))
    ids = [p["id"] for p in prods]

    def user_session(u):
        times = []
        cl = httpx.Client(timeout=60)
        for k in range(15):
            t = time.perf_counter()
            if k % 3 == 0:
                cl.post(API + "/orders", headers=H(P), json={"line_items": [{"product_id": random.choice(ids), "quantity": 1}], "payment_method": "cash"})
            elif k % 3 == 1:
                cl.get(API + f"/products/{random.choice(ids)}", headers=H(P))
            else:
                cl.get(API + "/customers", headers=H(P))
            times.append((time.perf_counter() - t) * 1000)
        return times

    with ThreadPoolExecutor(20) as pool:
        lat = sorted(x for ts in pool.map(user_session, range(20)) for x in ts)
    p95 = lat[int(len(lat) * 0.95) - 1]
    check("TC-22", "5.1", f"API p95 with 20 concurrent users, 1,000 products: {p95:.0f} ms (target <= 500 ms)", p95 <= 500, f"{p95:.0f} ms")

    batch = [{"line_items": [{"product_id": random.choice(ids), "quantity": 1}], "payment_method": "cash", "client_id": f"p{RUN}-{i}"} for i in range(500)]
    t0 = time.perf_counter()
    for i in range(0, 500, 100):
        post("/sync/push", {"orders": batch[i:i + 100]}, P)
    secs = time.perf_counter() - t0
    check("TC-22", "5.1", f"500 queued records synced in {secs:.1f} s (target <= 60 s)", secs <= 60, f"{secs:.1f} s")

    vt = []
    phrases = ["chawal ka stock kitna hai", "aaj ki sale batao", "Item 5 ka rate kya hai", "2 kilo Item 7 becho", "kal barish hogi kya"]
    for i in range(100):
        t = time.perf_counter()
        post("/ai/intent", {"text": phrases[i % len(phrases)]}, P)
        vt.append((time.perf_counter() - t) * 1000)
    vt.sort()
    p90 = vt[89]
    check("TC-22", "5.1", f"Voice classification + reply (server side) p90: {p90:.0f} ms of the 5 s budget", p90 <= 2000, f"{p90:.0f} ms")

# ───────────────────────── Summary ─────────────────────────
RESULTS.append({"tc": "TC-23", "requirement": "5.5", "check": "Usability session with 5 shopkeepers", "passed": None, "detail": "manual"})
passed = sum(1 for r in RESULTS if r["passed"] is True)
failed = [r for r in RESULTS if r["passed"] is False]
print(f"\n{passed} passed, {len(failed)} failed, 1 manual (TC-23 usability session)")
out = Path(__file__).with_name("acceptance_results.json")
out.write_text(json.dumps({"base": BASE, "run": RUN, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                           "passed": passed, "failed": len(failed), "results": RESULTS}, indent=2, ensure_ascii=False), encoding="utf-8")
print(f"Results written to {out}")
