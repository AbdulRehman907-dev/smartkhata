"""Owner password reset with a recovery code, and partner (co-owner) logins."""
import pytest  # type: ignore
from httpx import AsyncClient  # type: ignore


async def _register(client, username="reset_owner", password="firstpass123"):
    res = await client.post("/api/auth/register", json={"username": username, "password": password,
                                                        "name": "Reset Owner", "store_name": "Reset Store"})
    assert res.status_code == 200, res.text
    return res.json()


@pytest.mark.asyncio
async def test_signup_returns_a_recovery_code_that_resets_the_password(client: AsyncClient):
    data = await _register(client)
    code = data["recovery_code"]
    assert code and len(code.replace("-", "")) == 12

    # lower case and without dashes is accepted
    res = await client.post("/api/auth/reset-password", json={
        "username": "reset_owner", "recovery_code": code.replace("-", "").lower(), "new_password": "secondpass456"})
    assert res.status_code == 200, res.text
    new_code = res.json()["recovery_code"]
    assert new_code != code

    assert (await client.post("/api/auth/login", json={"username": "reset_owner", "password": "firstpass123"})).status_code == 401
    assert (await client.post("/api/auth/login", json={"username": "reset_owner", "password": "secondpass456"})).status_code == 200
    # the old code is used up
    again = await client.post("/api/auth/reset-password", json={
        "username": "reset_owner", "recovery_code": code, "new_password": "thirdpass789"})
    assert again.status_code == 400


@pytest.mark.asyncio
async def test_wrong_recovery_codes_lock_the_account(client: AsyncClient):
    await _register(client, "lock_owner")
    for _ in range(5):
        r = await client.post("/api/auth/reset-password", json={
            "username": "lock_owner", "recovery_code": "AAAA-BBBB-CCCC", "new_password": "whatever123"})
    assert r.status_code == 400
    r = await client.post("/api/auth/reset-password", json={
        "username": "lock_owner", "recovery_code": "AAAA-BBBB-CCCC", "new_password": "whatever123"})
    assert r.status_code == 423


@pytest.mark.asyncio
async def test_reset_rules(client: AsyncClient):
    code = (await _register(client, "rules_owner"))["recovery_code"]
    short = await client.post("/api/auth/reset-password", json={
        "username": "rules_owner", "recovery_code": code, "new_password": "short"})
    assert short.status_code == 400
    unknown = await client.post("/api/auth/reset-password", json={
        "username": "nobody_here", "recovery_code": code, "new_password": "longenough1"})
    assert unknown.status_code == 400


@pytest.mark.asyncio
async def test_existing_owner_can_create_a_recovery_code(client: AsyncClient, owner_headers):
    res = await client.post("/api/auth/recovery-code", headers=owner_headers)
    assert res.status_code == 200 and res.json()["recovery_code"]


@pytest.mark.asyncio
async def test_partner_gets_full_access_to_the_same_shop(client: AsyncClient, owner_headers):
    h = owner_headers
    await client.post("/api/customers", json={"name": "Shared Customer", "phone": "03000000001"}, headers=h)

    res = await client.post("/api/auth/partners", json={"name": "Partner", "username": "the_partner",
                                                        "password": "partnerpass1"}, headers=h)
    assert res.status_code == 200, res.text
    partner_id = res.json()["id"]

    login = (await client.post("/api/auth/login", json={"username": "the_partner", "password": "partnerpass1"})).json()
    assert login["role"] == "owner"
    ph = {"Authorization": f"Bearer {login['access_token']}"}
    names = [c["name"] for c in (await client.get("/api/customers", headers=ph)).json()]
    assert "Shared Customer" in names                      # same shop's data
    assert (await client.get("/api/reports/dashboard", headers=ph)).status_code == 200  # owner-only report

    partners = (await client.get("/api/auth/partners", headers=h)).json()
    assert {p["username"] for p in partners} >= {"the_partner"}
    assert any(p["is_main_owner"] for p in partners)

    # removing the partner locks them out at once
    assert (await client.delete(f"/api/auth/partners/{partner_id}", headers=h)).status_code == 200
    assert (await client.get("/api/customers", headers=ph)).status_code in (401, 403)


@pytest.mark.asyncio
async def test_partner_rules(client: AsyncClient, owner_headers, employee_headers, other_shop_headers):
    h = owner_headers
    assert (await client.post("/api/auth/partners", json={"name": "X", "username": "x_partner", "password": "short"},
                              headers=h)).status_code == 400
    assert (await client.post("/api/auth/partners", json={"name": "X", "username": "x_partner", "password": "longpass12"},
                              headers=employee_headers)).status_code == 403
    main = next(p for p in (await client.get("/api/auth/partners", headers=h)).json() if p["is_main_owner"])
    assert (await client.delete(f"/api/auth/partners/{main['id']}", headers=h)).status_code == 400
    # another shop cannot remove this shop's owner
    assert (await client.delete(f"/api/auth/partners/{main['id']}", headers=other_shop_headers)).status_code == 404
