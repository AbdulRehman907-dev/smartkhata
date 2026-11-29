"""Multi-record operations are all-or-nothing (SRS 2.3, SDD 3.1.2 / Section 6)."""
import asyncio

import pytest  # type: ignore
from httpx import AsyncClient  # type: ignore


async def _product(client, h, name, stock=10.0, price=100.0):
    res = await client.post("/api/products", json={
        "name": name, "category": "Grocery", "unit": "kg",
        "buying_price": price - 20, "selling_price": price, "current_stock": stock}, headers=h)
    return res.json()


async def _stock(client, h, pid):
    return (await client.get(f"/api/products/{pid}", headers=h)).json()["current_stock"]


@pytest.mark.asyncio
async def test_purchase_with_bad_item_changes_nothing(client: AsyncClient, owner_headers):
    h = owner_headers
    rice = await _product(client, h, "Rice")
    sup = (await client.post("/api/suppliers", json={"name": "Farooq Traders", "phone": "0300"}, headers=h)).json()
    res = await client.post("/api/suppliers/purchase-orders", json={
        "supplier_id": sup["id"], "amount_paid_now": 100,
        "line_items": [
            {"product_id": rice["id"], "quantity": 5, "unit_cost": 70},
            {"product_id": "does-not-exist", "quantity": 1, "unit_cost": 10},
        ]}, headers=h)
    assert res.status_code in (400, 500)
    # The first line's stock increase was rolled back with everything else
    assert await _stock(client, h, rice["id"]) == 10.0
    supplier = (await client.get(f"/api/suppliers/{sup['id']}", headers=h)).json()
    assert supplier.get("total_purchased", 0) == 0
    assert (await client.get("/api/cashbook/expenses", headers=h)).json() == []


@pytest.mark.asyncio
async def test_purchase_updates_stock_price_balance_and_wallet(client: AsyncClient, owner_headers):
    h = owner_headers
    rice = await _product(client, h, "Rice")
    sup = (await client.post("/api/suppliers", json={"name": "Farooq Traders", "phone": "0300"}, headers=h)).json()
    res = await client.post("/api/suppliers/purchase-orders", json={
        "supplier_id": sup["id"], "amount_paid_now": 3000, "wallet": "bank",
        "line_items": [{"product_id": rice["id"], "quantity": 50, "unit_cost": 100}]}, headers=h)
    assert res.status_code == 200, res.text
    assert await _stock(client, h, rice["id"]) == 60.0
    prod = (await client.get(f"/api/products/{rice['id']}", headers=h)).json()
    assert prod["buying_price"] == 100.0
    supplier = (await client.get(f"/api/suppliers/{sup['id']}", headers=h)).json()
    assert supplier["balance_owed"] == 2000.0
    ledger = (await client.get("/api/cashbook/ledger", headers=h)).json()
    assert ledger["wallet_balances"]["bank"] == -3000.0
    # Paying more than the total is refused
    bad = await client.post("/api/suppliers/purchase-orders", json={
        "supplier_id": sup["id"], "amount_paid_now": 9999,
        "line_items": [{"product_id": rice["id"], "quantity": 1, "unit_cost": 100}]}, headers=h)
    assert bad.status_code in (400, 500)


@pytest.mark.asyncio
async def test_sale_failing_midway_is_rolled_back(client: AsyncClient, owner_headers, monkeypatch):
    h = owner_headers
    rice = await _product(client, h, "Rice")
    cust = (await client.post("/api/customers", json={"name": "Ali", "phone": "0311"}, headers=h)).json()

    import app.services.order_service as order_service

    async def boom():
        raise RuntimeError("simulated crash after stock was deducted")

    # Fails after stock and khata were already changed, before the order is saved
    monkeypatch.setattr(order_service, "_next_invoice_no", boom)
    res = await client.post("/api/orders", json={
        "line_items": [{"product_id": rice["id"], "quantity": 3}],
        "payment_method": "credit", "customer_id": cust["id"]}, headers=h)
    assert res.status_code == 500

    assert await _stock(client, h, rice["id"]) == 10.0
    assert (await client.get(f"/api/customers/{cust['id']}", headers=h)).json()["balance_due"] == 0.0
    assert (await client.get("/api/orders", headers=h)).json() == []


@pytest.mark.asyncio
async def test_two_sales_of_the_last_items_never_oversell(client: AsyncClient, owner_headers):
    h = owner_headers
    rice = await _product(client, h, "Rice", stock=5.0)
    order = {"line_items": [{"product_id": rice["id"], "quantity": 4}], "payment_method": "cash"}
    r1, r2 = await asyncio.gather(
        client.post("/api/orders", json=order, headers=h),
        client.post("/api/orders", json=order, headers=h),
    )
    assert sorted([r1.status_code, r2.status_code]) == [200, 400]
    assert await _stock(client, h, rice["id"]) == 1.0
    assert len((await client.get("/api/orders", headers=h)).json()) == 1


@pytest.mark.asyncio
async def test_failed_voice_action_keeps_confirmation_unused(client: AsyncClient, owner_headers, monkeypatch):
    h = owner_headers
    await client.post("/api/customers", json={"name": "Muhammad Ali", "phone": "03119876543"}, headers=h)
    preview = (await client.post("/api/ai/intent", json={"text": "Muhammad Ali ne 500 rupay diye"}, headers=h)).json()

    import app.routers.ai as ai_router

    async def broken(*args, **kwargs):
        raise RuntimeError("simulated failure while executing")

    monkeypatch.setattr(ai_router, "classify_and_execute_intent", broken)
    # The test client re-raises unhandled server errors (a real client gets HTTP 500)
    with pytest.raises(RuntimeError):
        await client.post("/api/ai/confirm", json={"action_token": preview["action_token"]}, headers=h)
    monkeypatch.undo()

    # The token was not used up by the failed attempt, so the user can still confirm
    ok = await client.post("/api/ai/confirm", json={"action_token": preview["action_token"]}, headers=h)
    assert ok.status_code == 200, ok.text


@pytest.mark.asyncio
async def test_stock_changes_work_for_legacy_product_ids(client: AsyncClient, owner_headers):
    """Seeded products also carry a short "id" (e.g. prod-004) that old orders refer to."""
    from app.database import get_database, set_current_shop, reset_current_shop
    from tests.conftest import shop_of
    h = owner_headers
    prod = await _product(client, h, "Cooking Oil", stock=40.0, price=470.0)
    tok = set_current_shop(shop_of(h))
    db = get_database()
    await db["products"].update_one({"_id": prod["id"]}, {"$set": {"id": "prod-004"}})
    cust = (await client.post("/api/customers", json={"name": "Ali", "phone": "0311"}, headers=h)).json()
    await db["orders"].insert_one({"_id": "legacy-order", "customer_id": cust["id"], "subtotal": 940.0, "discount": 0.0,
                                   "total_amount": 940.0, "payment_method": "credit", "amount_paid_now": 0.0,
                                   "amount_added_to_khata": 940.0, "created_at": "2026-11-01T10:00:00+00:00",
                                   "line_items": [{"product_id": "prod-004", "product_name": "Cooking Oil", "quantity": 2,
                                                   "unit_price": 470.0, "buying_price": 400.0, "line_total": 940.0}]})
    await db["customers"].update_one({"_id": cust["id"]}, {"$set": {"balance_due": 940.0}})
    reset_current_shop(tok)
    res = await client.post("/api/orders/legacy-order/returns", json={"order_id": "legacy-order", "lines": [{"product_id": "prod-004", "quantity": 1}]}, headers=h)
    assert res.status_code == 200, res.text
    assert await _stock(client, h, prod["id"]) == 41.0
