"""Users change their own password (SRS FR-01, 5.2)."""
import pytest  # type: ignore
from httpx import AsyncClient  # type: ignore

URL = "/api/auth/change-password"


async def _login(client, username, password):
    return (await client.post("/api/auth/login", json={"username": username, "password": password})).status_code


@pytest.mark.asyncio
async def test_owner_changes_password(client: AsyncClient, owner_headers):
    h = owner_headers
    assert (await client.post(URL, json={"current_password": "wrong-one", "new_password": "newpass123"}, headers=h)).status_code == 400
    assert (await client.post(URL, json={"current_password": "password123", "new_password": "short"}, headers=h)).status_code == 400
    assert (await client.post(URL, json={"current_password": "password123", "new_password": "password123"}, headers=h)).status_code == 400
    assert await _login(client, "owner_test", "password123") == 200  # failed attempts changed nothing

    assert (await client.post(URL, json={"current_password": "password123", "new_password": "newpass123"}, headers=h)).status_code == 200
    assert await _login(client, "owner_test", "password123") == 401
    assert await _login(client, "owner_test", "newpass123") == 200


@pytest.mark.asyncio
async def test_employee_changes_own_password_and_login_required(client: AsyncClient, employee_headers):
    res = await client.post(URL, json={"current_password": "password123", "new_password": "staffpass99"}, headers=employee_headers)
    assert res.status_code == 200
    assert await _login(client, "emp_test", "staffpass99") == 200
    assert (await client.post(URL, json={"current_password": "a", "new_password": "bbbbbbbbb"})).status_code == 401
