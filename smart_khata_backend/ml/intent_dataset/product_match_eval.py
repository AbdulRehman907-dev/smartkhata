"""How well spoken product names are found (22 Dec 2026): Roman Urdu, Urdu script, Punjabi and the spellings the
phone's speech recogniser writes.

    py -3.13 ml/intent_dataset/product_match_eval.py               # dev and final sets
    py -3.13 ml/intent_dataset/product_match_eval.py final         # one set
    py -3.13 ml/intent_dataset/product_match_eval.py dev --grid    # thresholds of the spelling matcher, on dev only

product_names_dev.jsonl    60 commands, used while building the Punjabi list and choosing the matcher's thresholds.
product_names_final.jsonl  97 commands written before the thresholds were chosen and scored once: the honest number.

Each command ("2 kilo chol pa do") goes through POST /api/ai/cart with an empty cart, in an in-memory shop with the
17 products below (two kinds of rice and two daals, as in a real shop). An answer counts as:
  right   the product added is one the command can mean, or (for "chawal" with two rices) the app asks which one
  asked   the app asks "did you mean ...?" / "which one?" and the right product is offered: one tap, nothing wrong saved
  wrong   another product is added, or the right one is not among those offered
  missed  the command is not understood

Four setups, each adding one layer:
  A  word lists only (as on 21 Dec)      C  + the per-shop spelling matcher (app/services/product_matcher.py)
  B  + Punjabi and everyday names        D  + the other names a shop types on its products (aliases)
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
os.chdir(BACKEND)

from httpx import AsyncClient, ASGITransport  # noqa: E402

from app.database import set_mock_db  # noqa: E402

set_mock_db(True)
from app.main import app  # noqa: E402
from app.services import ai_service, product_matcher  # noqa: E402

CATALOGUE = [  # name, Urdu name, unit, other names a shop owner would type
    ("Basmati Rice", "باسمتی چاول", "kg", []),
    ("Sella Rice", "سیلا چاول", "kg", ["kainat", "sela"]),
    ("Sugar", "چینی", "kg", []),
    ("Chakki Atta", "چکی آٹا", "kg", []),
    ("Cooking Oil", "تیل", "litre", []),
    ("Banaspati Ghee", "بناسپتی گھی", "kg", ["dalda"]),
    ("Tapal Danedar Tea", "ٹپال دانے دار چائے", "pack", ["patti"]),
    ("Milk Pack", "دودھ", "litre", []),
    ("Eggs", "انڈے", "dozen", []),
    ("Salt", "نمک", "pack", []),
    ("Masoor Daal", "مسور دال", "kg", ["masar"]),
    ("Chana Daal", "چنے کی دال", "kg", ["chana", "cholay"]),
    ("Lux Soap", "لکس صابن", "piece", []),
    ("Red Chilli", "لال مرچ", "pack", ["mirch", "mirchi"]),
    ("Surf Excel", "سرف", "pack", []),
    ("Besan", "بیسن", "kg", []),
    ("Gur", "گڑ", "kg", []),
]
SETUPS = {"A": (False, False, False), "B": (True, False, False), "C": (True, True, False), "D": (True, True, True)}


def load(name):
    with open(HERE / f"product_names_{name}.jsonl", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


async def shop(client, aliases: bool, n: int):
    r = await client.post("/api/auth/register", json={"username": f"pm_eval_{n}", "password": "password123", "name": "Eval"})
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ids = {}
    for name, urdu, unit, names in CATALOGUE:
        r = await client.post("/api/products", json={"name": name, "urdu_name": urdu, "category": "G", "unit": unit,
                                                     "buying_price": 80, "selling_price": 100, "current_stock": 500,
                                                     "aliases": names if aliases else []}, headers=h)
        ids[r.json()["id"]] = name
    return h, ids


def outcome(res, any_of, ids):
    added = [ids.get(line["product_id"]) for line in res.get("cart", [])] if res.get("ok") else []
    offered = [o.get("name") for o in res.get("options") or []]
    if added:
        return "right" if added[0] in any_of else "wrong"
    if offered:
        if any(o in any_of for o in offered):
            return "right" if len(any_of) > 1 else "asked"
        return "wrong"
    return "missed"


async def score(rows, setup, client, n, show=False):
    regional, matcher, aliases = SETUPS[setup]
    ai_service.USE_REGIONAL_NAMES, product_matcher.USE_MATCHER = regional, matcher
    h, ids = await shop(client, aliases, n)
    counts = Counter()
    for row in rows:
        r = await client.post("/api/ai/cart", json={"text": row["text"], "cart": []}, headers=h)
        res = r.json()
        o = outcome(res, row["any_of"], ids)
        counts[o] += 1
        if show and o in ("wrong", "missed"):
            print(f"    {o:6} {row['text']!r} -> {res.get('reply', '')[:90]}")
    return counts


def line(setup, counts, total):
    pct = lambda k: 100.0 * counts[k] / total  # noqa: E731
    return (f"  {setup}  right {pct('right'):5.1f}%   right or one tap {pct('right') + pct('asked'):5.1f}%   "
            f"wrong {pct('wrong'):4.1f}%   missed {pct('missed'):4.1f}%   (n={total})")


async def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sets = args or ["dev", "final"]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        n = 0
        if "--grid" in sys.argv:
            rows = load(sets[0])
            for accept in (0.5, 0.55, 0.6, 0.62, 0.65, 0.7, 0.75):
                for suggest in (0.3, 0.38, 0.45):
                    product_matcher.ACCEPT, product_matcher.SUGGEST = accept, suggest
                    n += 1
                    c = await score(rows, "C", client, n)
                    print(f"ACCEPT {accept:.2f} SUGGEST {suggest:.2f}" + line("C", c, len(rows)))
            return
        for name in sets:
            rows = load(name)
            print(f"{name} ({len(rows)} commands)")
            for setup in SETUPS:
                n += 1
                c = await score(rows, setup, client, n, show="--show" in sys.argv and setup == "D")
                print(line(setup, c, len(rows)))


if __name__ == "__main__":
    asyncio.run(main())
