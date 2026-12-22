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
async def test_each_phone_type_gets_an_apk_it_can_install(client: AsyncClient, tmp_path, monkeypatch):
    """22 Dec 2026: a small APK per phone type (?abi=), and one that fits every phone for whoever does not say."""
    import hashlib
    import app.routers.app_update as upd
    monkeypatch.setattr(upd, "_BUILD", tmp_path / "build")
    monkeypatch.setattr(upd, "_STATIC", tmp_path)

    async def offered(**params):
        v = (await client.get("/api/app/version", params=params)).json()
        body = (await client.get(v["download_url"])).content
        assert v["sha256"] == hashlib.sha256(body).hexdigest()  # what is announced is what is sent
        return body

    (tmp_path / "smart_khata.apk").write_bytes(b"fits every phone")
    assert 'abi=arm64-v8a' not in (await client.get("/update")).text  # no small APK yet, no link to it
    (tmp_path / "smart_khata-arm64-v8a.apk").write_bytes(b"64-bit only")
    assert await offered(abi="arm64-v8a") == b"64-bit only"
    assert await offered() == b"fits every phone"  # apps before build 14 may be on a 32-bit phone
    assert await offered(abi="armeabi-v7a") == b"fits every phone"
    assert await offered(abi="../../secret") == b"fits every phone"  # an unknown type never reaches the file system
    assert 'abi=arm64-v8a' in (await client.get("/update")).text
