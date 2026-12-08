"""Whole-system accuracy of the voice commands: the saved intent model AND the rules in
app/services/ai_service.py, on sentences written by hand and never used for training.

    py -3.13 ml/intent_dataset/system_eval.py               # both sets
    py -3.13 ml/intent_dataset/system_eval.py final_eval    # one set

fresh_eval.jsonl  152 sentences written on 8 Dec 2026 before the synonym work; its mistakes
                  were looked at while choosing synonyms, so it is a development set.
final_eval.jsonl  152 sentences written next, before any change was made, and scored once
                  at the end: the honest number.

Each sentence goes through /api/ai/intent in an in-memory shop seeded with the lexicon's
products, customers, staff and suppliers. A command counts as right only when the system's
intent is the labelled one; "please repeat" counts as wrong.
"""
import asyncio
import json
import os
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(HERE))
os.chdir(BACKEND)

from httpx import AsyncClient, ASGITransport  # noqa: E402

from app.database import set_mock_db  # noqa: E402

set_mock_db(True)
from app.main import app  # noqa: E402
from app.services.intent_model import predict_intent  # noqa: E402
import lexicon  # noqa: E402

UNITS = {"oil": "litre", "milk": "litre", "eggs": "dozen"}


async def seed_shop(c, h):
    for p in lexicon.PRODUCTS:
        r = await c.post("/api/products", json={
            "name": p["en"][0].title(), "urdu_name": p["ur"][0], "category": "G", "unit": UNITS.get(p["value"], "kg"),
            "buying_price": 80, "selling_price": 100, "current_stock": 50}, headers=h)
        assert r.status_code == 200, r.text
    for i, cu in enumerate(lexicon.CUSTOMERS):
        r = await c.post("/api/customers", json={"name": cu["value"], "phone": f"0300{1000000 + i}",
                                                 "opening_balance": 500}, headers=h)
        assert r.status_code in (200, 201), r.text
    for e in lexicon.EMPLOYEES:
        r = await c.post("/api/employees", json={"name": e["value"], "role_title": "Staff", "salary_type": "monthly",
                                                 "salary_rate": 25000, "phone": "0300"}, headers=h)
        assert r.status_code == 200, r.text
    for i, s in enumerate(lexicon.SUPPLIERS):
        r = await c.post("/api/suppliers", json={"name": s["value"], "phone": f"0311{1000000 + i}"}, headers=h)
        assert r.status_code == 200, r.text


async def score(name):
    rows = [json.loads(l) for l in (HERE / f"{name}.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    model_ok = system_ok = 0
    repeat = Counter()
    wrong = []
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/api/auth/register", json={"username": f"eval_{name}", "password": "password123",
                                                     "name": "Eval Shop", "role": "owner"})
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        await seed_shop(c, h)
        for row in rows:
            model_ok += predict_intent(row["text"])[0] == row["intent"]
            got = (await c.post("/api/ai/intent", json={"text": row["text"]}, headers=h)).json().get("intent")
            if got == row["intent"]:
                system_ok += 1
            else:
                repeat[got == "unknown"] += 1
                wrong.append(f"  {row['intent']:18s} -> {got!s:18s} {row['text']}")
    n = len(rows)
    print(f"{name}: system {system_ok}/{n} = {system_ok / n:.1%}   model alone {model_ok}/{n} = {model_ok / n:.1%}   "
          f"misses: {repeat[True]} asked to repeat, {repeat[False]} wrong guess (a change still needs a yes)")
    print("\n".join(wrong))


async def main():
    for name in sys.argv[1:] or ["fresh_eval", "final_eval"]:
        await score(name)


asyncio.run(main())
