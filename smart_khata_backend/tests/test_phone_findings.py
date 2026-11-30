"""Bugs found while testing on a real phone (29 Nov 2026)."""
import pytest  # type: ignore
from httpx import AsyncClient  # type: ignore

from app.services.ai_service import _extract_quantity_from_segment


async def _intent(client, h, text):
    return (await client.post("/api/ai/intent", json={"text": text}, headers=h)).json()


@pytest.mark.parametrize("text", [
    "طارق محمود کو 400 کی چینی ادھار دو",
    "Tariq Mahmood ko 400 ki cheeni udhaar do",
    "Tariq Mahmood ko 400 rupay ki cheeni udhaar do",
])
@pytest.mark.asyncio
async def test_rupee_worth_sale_divides_amount_by_price(client: AsyncClient, owner_headers, text):
    """'400 کی چینی' means sugar worth Rs. 400, not 40 kg (or 2 kg from the verb 'دو')."""
    h = owner_headers
    await client.post("/api/products", json={"name": "White Sugar", "urdu_name": "چینی", "category": "Grocery",
                                             "unit": "kg", "buying_price": 130, "selling_price": 150,
                                             "current_stock": 50}, headers=h)
    await client.post("/api/customers", json={"name": "Tariq Mahmood", "phone": "03001112233"}, headers=h)

    res = await _intent(client, h, text)
    assert res["intent"] == "create_order"
    assert res["entities"]["payment_method"] == "credit"
    assert res["entities"]["customer"] == "Tariq Mahmood"
    assert abs(res["entities"]["estimated_total"] - 400) < 1
    assert res["entities"]["items"] == ["2.67 kg White Sugar"]


def test_number_before_ki_is_not_a_quantity():
    # The regex used to stop at "40" so the "کی" (worth) check never saw "400".
    assert _extract_quantity_from_segment("400 کی چینی") != 40.0
    assert _extract_quantity_from_segment("2 kilo cheeni") == 2.0


@pytest.mark.asyncio
async def test_total_balance_ignores_customer_advances(client: AsyncClient, owner_headers):
    """A customer who paid in advance (negative balance) must not reduce 'total pending'."""
    h = owner_headers
    owes = (await client.post("/api/customers", json={"name": "Hamza", "phone": "03004445566",
                                                      "opening_balance": 500}, headers=h)).json()
    paid = (await client.post("/api/customers", json={"name": "Waqas", "phone": "03007778899"}, headers=h)).json()
    r = await client.post("/api/customers/payments", json={"customer_id": paid["id"], "amount": 1200}, headers=h)
    assert r.status_code in (200, 201)

    res = await _intent(client, h, "sab ka baqaya batao")
    assert res["intent"] == "check_balance"
    assert res["entities"]["total_pending"] == 500
    assert res["entities"]["total_advance"] == 1200
    assert owes["id"]


@pytest.mark.asyncio
async def test_no_update_offered_without_an_apk(client: AsyncClient, monkeypatch):
    """The server must not announce a new version it cannot serve (phone showed 'Download failed (HTTP 404)')."""
    from app.routers import app_update as upd
    monkeypatch.setattr(upd, "get_apk_file_and_size", lambda: (None, 0.0))
    data = (await client.get("/api/app/version")).json()
    assert data["version_code"] <= 1  # the app ships as versionCode 1 (pubspec 1.0.0+1)
    assert (await client.get("/api/app/download")).status_code == 404


# ── Fixes from the code review of main...feat/voice-model-and-srs-gaps ─────────
from app.services.ai_service import _spoken_numbers, _extract_amount, _best_name_match  # noqa: E402


@pytest.mark.parametrize("text,expected", [
    ("Ali ne 1,500 rupay diye", 1500.0), ("Ali ne Rs.500 diye", 500.0), ("bijli ka bill 2000.", 2000.0),
    ("Ali ne sawa sau rupay diye", 125.0), ("pone hazar", 750.0), ("saarhe teen sau", 350.0),
])
def test_spoken_amounts(text, expected):
    assert _extract_amount(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("Muhammad Ali ko ek kilo chawal 320 rupay udhaar becho", 1.0),
    ("saat kilo atta 2240 rupay", 7.0),
    ("ek packet chai 0312 1234567", 1.0),
    ("500 rupay ki cheeni becho", 1.0),
])
def test_money_and_phone_numbers_are_not_quantities(text, expected):
    assert _extract_quantity_from_segment(text) == expected


def test_supplier_name_matches_whole_words_only():
    sups = [{"name": "Ali"}, {"name": "Khalid Traders"}]
    assert _best_name_match("supplier khalid ko 500 rupay de do", sups)["name"] == "Khalid Traders"


@pytest.mark.asyncio
async def test_khate_mein_sale_is_credit_and_owner_may_exceed_limit(client: AsyncClient, owner_headers):
    h = owner_headers
    await client.post("/api/products", json={"name": "White Sugar", "urdu_name": "چینی", "category": "G", "unit": "kg",
                                             "buying_price": 130, "selling_price": 150, "current_stock": 50}, headers=h)
    cust = (await client.post("/api/customers", json={"name": "Hamza Iqbal", "phone": "03001239876",
                                                      "credit_limit": 100}, headers=h)).json()
    res = await _intent(client, h, "Hamza Iqbal ke khate mein 2 kilo cheeni likh do")
    assert res["intent"] == "create_order" and res["entities"]["payment_method"] == "credit"
    done = (await client.post("/api/ai/confirm", json={"action_token": res["action_token"]}, headers=h)).json()
    assert "✅" in done["reply"]
    c = (await client.get(f"/api/customers/{cust['id']}", headers=h)).json()
    assert c["balance_due"] == 300


@pytest.mark.asyncio
async def test_disable_login_also_covers_logins_linked_by_employee_id(client: AsyncClient, owner_headers):
    from app.database import get_raw_database
    h = owner_headers
    emp = (await client.post("/api/employees", json={"name": "Usman", "role_title": "Helper", "salary_type": "monthly", "salary_rate": 0, "phone": "03005556677"},
                             headers=h)).json()
    assert emp["salary_rate"] == 0  # 0 is a real salary, not "use the default"
    reg = await client.post("/api/employees/" + emp["id"] + "/login", json={"username": "usman_l", "password": "pass1234"},
                            headers=h)
    assert reg.status_code in (200, 201), reg.text
    users = get_raw_database()["users"]
    u = await users.find_one({"username": "usman_l"})
    await users.update_one({"_id": u["_id"]}, {"$set": {"employee_id": emp["id"]}})
    # Simulate an older login linked only from the user side
    await get_raw_database()["employees"].update_one({"_id": emp["id"]}, {"$set": {"user_account_id": None}})
    r = await client.post(f"/api/employees/{emp['id']}/login/disable", headers=h)
    assert r.status_code == 200
    assert (await users.find_one({"username": "usman_l"}))["is_active"] is False


def test_old_and_web_reencoded_backups_still_verify():
    import copy
    import hashlib
    import json
    from app.services import backup_service as b
    old = {"version": "1.1", "shop_id": "s1", "products": [{"id": "p1", "selling_price": 320.0}],
           **{k: [] for k in ["suppliers", "customers", "orders", "employees", "attendance", "expenses"]}}
    body = {k: old.get(k, []) for k in ["products", "suppliers", "customers", "orders", "employees", "attendance", "expenses"]}
    body.update(shop_id="s1", version="1.1")
    old["checksum"] = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, default=str)
                                     .encode("utf-8")).hexdigest()
    assert b._checksum_ok(old)  # exported by the main build (7 collections)
    new = copy.deepcopy(old)
    new["checksum"] = b._checksum(new)
    web = copy.deepcopy(new)
    web["products"][0]["selling_price"] = 320  # dart2js writes 320.0 as 320
    assert b._checksum_ok(web)
    web["products"][0]["selling_price"] = 1
    assert not b._checksum_ok(web)


@pytest.mark.asyncio
async def test_report_summary_includes_returns(client: AsyncClient, owner_headers):
    r = (await client.get("/api/reports/summary?start_date=2026-01-01&end_date=2026-12-31", headers=owner_headers)).json()
    assert "total_returns" in r
