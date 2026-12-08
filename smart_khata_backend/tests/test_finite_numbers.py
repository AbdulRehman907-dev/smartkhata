"""A number sent to the server must be finite (8 Dec 2026).

A program other than the app could send NaN or Infinity, as a JSON number or as text. Add Stock saved it as the
product's buying price, and every later list of products failed: NaN cannot be written as JSON. The app itself
never sends one.
"""
import json

import pytest  # type: ignore
from httpx import AsyncClient  # type: ignore
from pydantic import BaseModel

from app.models import schemas

NOT_FINITE = [float("nan"), float("inf"), float("-inf"), "NaN", "Infinity", "-inf"]


async def _send(client, method, url, body, h):
    # httpx refuses to write NaN, so the body is written the way another program could write it
    return await client.request(method, url, content=json.dumps(body), headers={**h, "Content-Type": "application/json"})


async def _rice(client, h):
    res = await client.post("/api/products", json={"name": "Basmati Rice", "category": "Grocery", "unit": "kg",
                                                   "buying_price": 80.0, "selling_price": 100.0, "current_stock": 10.0},
                            headers=h)
    assert res.status_code == 200, res.text
    return res.json()


async def _unchanged(client, h, rice):
    listed = await client.get("/api/products", headers=h)
    assert listed.status_code == 200, listed.text
    prod = next(p for p in listed.json() if p["id"] == rice["id"])
    assert (prod["current_stock"], prod["buying_price"], prod["selling_price"]) == (10.0, 80.0, 100.0)


@pytest.mark.parametrize("field", ["quantity_change", "buying_price", "selling_price"])
@pytest.mark.parametrize("value", NOT_FINITE, ids=repr)
async def test_add_stock_refuses_a_number_that_is_not_finite(client: AsyncClient, owner_headers, field, value):
    h = owner_headers
    rice = await _rice(client, h)
    body = {"product_id": rice["id"], "quantity_change": 5, "reason": "purchase_restock", field: value}
    res = await _send(client, "POST", "/api/products/adjust-stock", body, h)
    assert res.status_code == 422, (res.status_code, res.text)
    await _unchanged(client, h, rice)


@pytest.mark.parametrize("value", NOT_FINITE, ids=repr)
async def test_a_product_price_that_is_not_finite_is_refused(client: AsyncClient, owner_headers, value):
    h = owner_headers
    rice = await _rice(client, h)
    new = {"name": "Daal", "category": "Grocery", "unit": "kg", "buying_price": value, "selling_price": 100.0}
    assert (await _send(client, "POST", "/api/products", new, h)).status_code == 422
    assert (await _send(client, "PUT", f"/api/products/{rice['id']}", {"selling_price": value}, h)).status_code == 422
    await _unchanged(client, h, rice)


def test_every_model_refuses_numbers_that_are_not_finite():
    models = [m for m in vars(schemas).values()
              if isinstance(m, type) and issubclass(m, BaseModel) and m.__module__ == schemas.__name__]
    assert len(models) > 40
    assert [m.__name__ for m in models if m.model_config.get("allow_inf_nan", True)] == []
