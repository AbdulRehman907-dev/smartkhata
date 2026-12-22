"""Employee & account management (SRS UC-13, FR-15) and the APK checksum (FR-16)."""
import pytest  # type: ignore
from httpx import AsyncClient  # type: ignore

EMP = {"name": "Kamran", "role_title": "Cashier", "salary_type": "monthly", "salary_rate": 25000, "phone": "0300"}


@pytest.mark.asyncio
async def test_edit_employee_and_validation(client: AsyncClient, owner_headers):
    emp = (await client.post("/api/employees", json=EMP, headers=owner_headers)).json()
    res = await client.put(f"/api/employees/{emp['id']}", json={"salary_rate": 28000, "role_title": "Senior Cashier", "casual_leave_quota": 10}, headers=owner_headers)
    assert res.status_code == 200
    body = res.json()
    assert body["salary_rate"] == 28000 and body["role_title"] == "Senior Cashier" and body["casual_leave_quota"] == 10
    assert (await client.put(f"/api/employees/{emp['id']}", json={"salary_type": "weekly"}, headers=owner_headers)).status_code == 400
    assert (await client.put("/api/employees/nope", json={"salary_rate": 1}, headers=owner_headers)).status_code == 404


@pytest.mark.asyncio
async def test_create_and_reset_login(client: AsyncClient, owner_headers):
    emp = (await client.post("/api/employees", json=EMP, headers=owner_headers)).json()
    assert (await client.post(f"/api/employees/{emp['id']}/login", json={"password": "password123"}, headers=owner_headers)).status_code == 400  # needs a username
    res = await client.post(f"/api/employees/{emp['id']}/login", json={"username": "kamran1", "password": "password123"}, headers=owner_headers)
    assert res.status_code == 200 and res.json()["username"] == "kamran1"
    login = await client.post("/api/auth/login", json={"username": "kamran1", "password": "password123"})
    assert login.status_code == 200 and login.json()["role"] == "employee" and login.json()["employee_id"] == emp["id"]

    # Reset the password (also clears a lockout)
    for _ in range(5):
        await client.post("/api/auth/login", json={"username": "kamran1", "password": "wrong-pass"})
    assert (await client.post("/api/auth/login", json={"username": "kamran1", "password": "password123"})).status_code == 423
    res = await client.post(f"/api/employees/{emp['id']}/login", json={"password": "newpassword9"}, headers=owner_headers)
    assert res.status_code == 200
    assert (await client.post("/api/auth/login", json={"username": "kamran1", "password": "newpassword9"})).status_code == 200
    assert (await client.post(f"/api/employees/{emp['id']}/login", json={"password": "short"}, headers=owner_headers)).status_code == 400


@pytest.mark.asyncio
async def test_deactivate_stops_login_and_payroll(client: AsyncClient, owner_headers):
    emp = (await client.post("/api/employees", json={**EMP, "create_login": True, "username": "kamran2", "password": "password123"}, headers=owner_headers)).json()
    tok = (await client.post("/api/auth/login", json={"username": "kamran2", "password": "password123"})).json()["access_token"]
    emp_h = {"Authorization": f"Bearer {tok}"}
    assert (await client.get("/api/products", headers=emp_h)).status_code == 200

    res = await client.post(f"/api/employees/{emp['id']}/deactivate", headers=owner_headers)
    assert res.status_code == 200 and res.json()["active"] is False
    # The existing session stops working immediately, and a new login is refused
    assert (await client.get("/api/products", headers=emp_h)).status_code == 403
    assert (await client.post("/api/auth/login", json={"username": "kamran2", "password": "password123"})).status_code == 403
    # Not included in payroll
    run = (await client.post("/api/payroll/generate", json={"month": "2026-06"}, headers=owner_headers)).json()
    assert all(l["employee_id"] != emp["id"] for l in run["lines"])

    res = await client.post(f"/api/employees/{emp['id']}/activate", headers=owner_headers)
    assert res.status_code == 200 and res.json()["active"] is True
    assert (await client.post("/api/auth/login", json={"username": "kamran2", "password": "password123"})).status_code == 200


@pytest.mark.asyncio
async def test_employee_management_is_owner_only(client: AsyncClient, owner_headers, employee_headers):
    emp = (await client.post("/api/employees", json=EMP, headers=owner_headers)).json()
    for method, url, body in [
        ("put", f"/api/employees/{emp['id']}", {"salary_rate": 1}),
        ("post", f"/api/employees/{emp['id']}/deactivate", None),
        ("post", f"/api/employees/{emp['id']}/login", {"username": "x1", "password": "password123"}),
    ]:
        kw = {"headers": employee_headers}
        if body is not None:
            kw["json"] = body
        assert (await getattr(client, method)(url, **kw)).status_code == 403


@pytest.mark.asyncio
async def test_app_version_publishes_apk_checksum(client: AsyncClient, tmp_path, monkeypatch):
    import hashlib
    import app.routers.app_update as upd
    apk = tmp_path / "smart_khata.apk"
    apk.write_bytes(b"fake apk bytes for checksum test")
    monkeypatch.setattr(upd, "get_apk_file_and_size", lambda: (apk, 0.0))
    data = (await client.get("/api/app/version")).json()
    assert data["sha256"] == hashlib.sha256(apk.read_bytes()).hexdigest()


@pytest.mark.asyncio
async def test_each_phone_type_gets_its_own_apk(client: AsyncClient, tmp_path, monkeypatch):
    """22 Dec 2026: one APK per phone type (split per ABI); arm64 is the default."""
    import hashlib
    import app.routers.app_update as upd
    monkeypatch.setattr(upd, "_BUILD", tmp_path / "build")
    monkeypatch.setattr(upd, "_STATIC", tmp_path)
    monkeypatch.setattr(upd, "POSSIBLE_APK_PATHS", [tmp_path / "build" / "app-release.apk", tmp_path / "smart_khata.apk"])
    (tmp_path / "smart_khata.apk").write_bytes(b"arm64 apk")
    (tmp_path / "smart_khata-armeabi-v7a.apk").write_bytes(b"32-bit arm apk")

    v7 = (await client.get("/api/app/version", params={"abi": "armeabi-v7a"})).json()
    assert v7["download_url"] == "/api/app/download?abi=armeabi-v7a"
    assert v7["sha256"] == hashlib.sha256(b"32-bit arm apk").hexdigest()
    assert (await client.get(v7["download_url"])).content == b"32-bit arm apk"

    arm64 = (await client.get("/api/app/version", params={"abi": "arm64-v8a"})).json()
    assert arm64["sha256"] == hashlib.sha256(b"arm64 apk").hexdigest()
    old_app = (await client.get("/api/app/version")).json()  # apps before build 14 send no abi
    assert old_app["sha256"] == arm64["sha256"] and old_app["download_url"] == "/api/app/download"

    # No x86_64 APK: that phone is offered no update rather than the arm64 file it cannot install
    x86 = (await client.get("/api/app/version", params={"abi": "x86_64"})).json()
    assert x86["version_code"] == 0
    assert (await client.get("/api/app/download", params={"abi": "x86_64"})).status_code == 404
