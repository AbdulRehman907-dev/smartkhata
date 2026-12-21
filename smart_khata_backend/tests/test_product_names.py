"""Product names in voice commands (22 Dec 2026): other names a shop gives a product, Punjabi and everyday names,
the per-shop spelling matcher, and learning a name when the shopkeeper picks what a word meant."""
import pytest  # type: ignore
import pytest_asyncio  # type: ignore
from httpx import AsyncClient  # type: ignore

from app.services.product_matcher import ShopVocabulary, normalize

PRODUCTS = [("Basmati Rice", "باسمتی چاول", "kg", []), ("Sella Rice", "سیلا چاول", "kg", ["kainat"]),
            ("Sugar", "چینی", "kg", []), ("Salt", "نمک", "pack", []), ("Cooking Oil", "تیل", "litre", []),
            ("Banaspati Ghee", "بناسپتی گھی", "kg", [])]


@pytest_asyncio.fixture
async def shop(client: AsyncClient, owner_headers):
    ids = {}
    for name, urdu, unit, aliases in PRODUCTS:
        r = await client.post("/api/products", json={"name": name, "urdu_name": urdu, "category": "G", "unit": unit,
                                                     "buying_price": 80, "selling_price": 100, "current_stock": 50,
                                                     "aliases": aliases}, headers=owner_headers)
        assert r.status_code == 200, r.text
        ids[name] = r.json()["id"]
    r = await client.post("/api/customers", json={"name": "Kamran", "phone": "03001239876", "opening_balance": 0},
                          headers=owner_headers)
    ids["Kamran"] = r.json()["id"]
    return ids


async def _say(client, h, text, **extra):
    r = await client.post("/api/ai/cart", json={"text": text, "cart": [], **extra}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _added(res, ids):
    names = {v: k for k, v in ids.items()}
    return [names.get(line["product_id"]) for line in res["cart"]] if res["ok"] else []


# Layer 1: the shop's own names for a product
@pytest.mark.asyncio
async def test_other_names_are_saved_cleaned_and_returned(client, owner_headers, shop):
    r = await client.put(f"/api/products/{shop['Sugar']}", json={"aliases": ["  khand ", "Khand", "", "shakkar  desi"]},
                         headers=owner_headers)
    assert r.status_code == 200, r.text
    assert r.json()["aliases"] == ["khand", "shakkar desi"]
    listed = {p["id"]: p for p in (await client.get("/api/products", headers=owner_headers)).json()}
    assert listed[shop["Sella Rice"]]["aliases"] == ["kainat"]


@pytest.mark.asyncio
async def test_a_shop_name_finds_the_product(client, owner_headers, shop):
    res = await _say(client, owner_headers, "2 kilo kainat")
    assert _added(res, shop) == ["Sella Rice"]
    await client.put(f"/api/products/{shop['Banaspati Ghee']}", json={"aliases": ["dalda"]}, headers=owner_headers)
    assert _added(await _say(client, owner_headers, "1 kilo dalda"), shop) == ["Banaspati Ghee"]


# Layer 4: Punjabi and everyday names
@pytest.mark.asyncio
@pytest.mark.parametrize("text,product", [("ik packet loon", "Salt"), ("do kilo shakkar", "Sugar"), ("ik kilo gheo", "Banaspati Ghee"),
                                          ("اک پیکٹ لون", "Salt"), ("دو کلو کھنڈ", "Sugar")])
async def test_punjabi_names(client, owner_headers, shop, text, product):
    assert _added(await _say(client, owner_headers, text), shop) == [product]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["2 kilo chol", "do kilo chaul pa do", "دو کلو چول"])
async def test_punjabi_rice_asks_which_of_two_rices(client, owner_headers, shop, text):
    res = await _say(client, owner_headers, text)
    assert not res["ok"] and {o["name"] for o in res["options"]} == {"Basmati Rice", "Sella Rice"}
    assert res["unknown_word"] and not res["learn"]  # "which rice" is asked each time unless the owner says otherwise


# Layer 3: the spelling matcher
def test_normalize_evens_out_spellings():
    assert normalize("Chaawal") == normalize("chawal") == "chaval"
    assert normalize("chaul") == "chol"
    assert normalize("cheenee") == normalize("chini")
    assert normalize("چاے") == normalize("چائے".replace("ئ", "ی"))


def test_vocabulary_ranks_the_closest_word_first():
    vocab = ShopVocabulary(["chawal", "cheeni", "tel", "basmati", "namak"])
    assert vocab.nearest("chawl")[0][0] == "chawal"
    assert vocab.nearest("basmti")[0][0] == "basmati"
    assert vocab.nearest("chawl")[0][1] > vocab.nearest("chawl")[1][1]


@pytest.mark.asyncio
@pytest.mark.parametrize("text,product", [("2 kilo cheni", "Sugar"), ("2 kilo basmti", "Basmati Rice"),
                                          ("2 kilo kainaat", "Sella Rice"), ("1 litre kuking oil", "Cooking Oil"),
                                          ("2 kilo sugr", "Sugar"), ("1 packet namk", "Salt")])
async def test_misheard_spellings_are_read_as_the_shops_word(client, owner_headers, shop, text, product):
    assert _added(await _say(client, owner_headers, text), shop) == [product]


@pytest.mark.asyncio
@pytest.mark.parametrize("text,product", [("1 litre tael", "Cooking Oil")])
async def test_a_less_sure_spelling_asks_did_you_mean(client, owner_headers, shop, text, product):
    res = await _say(client, owner_headers, text)
    assert not res["ok"] and res["cart"] == [] and "Did you mean" in res["reply"]
    assert product in [o["name"] for o in res["options"]] and res["unknown_word"] and res["learn"]


@pytest.mark.asyncio
async def test_customer_names_and_command_words_are_never_changed(client, owner_headers, shop):
    res = await _say(client, owner_headers, "Kamran ke khate mein")
    assert res["customer"]["id"] == shop["Kamran"]
    res = await _say(client, owner_headers, "jazzcash se")
    assert res["action"] == "payment" and res["payment_method"] == "jazzcash"


@pytest.mark.asyncio
async def test_main_voice_screen_reads_misheard_product_words_too(client, owner_headers, shop):
    r = await client.post("/api/ai/intent", json={"text": "basmti ka stock kitna hai"}, headers=owner_headers)
    assert r.status_code == 200, r.text
    assert "Basmati" in r.json()["reply"]


# Layer 2: learn a name when the shopkeeper picks what a word meant
@pytest.mark.asyncio
async def test_picking_a_product_for_a_word_reads_the_command_with_it(client, owner_headers, shop):
    res = await _say(client, owner_headers, "2 kilo chol", prefer={"word": "chol", "product_id": shop["Sella Rice"]})
    assert _added(res, shop) == ["Sella Rice"]
    again = await _say(client, owner_headers, "2 kilo chol")  # not remembered unless saved
    assert not again["ok"]


@pytest.mark.asyncio
async def test_owner_saves_a_learnt_name_and_it_is_used_from_then_on(client, owner_headers, shop):
    r = await client.post(f"/api/products/{shop['Sella Rice']}/aliases", json={"alias": "chol"}, headers=owner_headers)
    assert r.status_code == 200 and r.json()["aliases"] == ["kainat", "chol"]
    assert _added(await _say(client, owner_headers, "2 kilo chol"), shop) == ["Sella Rice"]
    # The same name taught for another product moves there: one name, one product
    r = await client.post(f"/api/products/{shop['Basmati Rice']}/aliases", json={"alias": "Chol"}, headers=owner_headers)
    assert r.json()["aliases"] == ["Chol"]
    sella = (await client.get(f"/api/products/{shop['Sella Rice']}", headers=owner_headers)).json()
    assert sella["aliases"] == ["kainat"]
    assert _added(await _say(client, owner_headers, "2 kilo chol"), shop) == ["Basmati Rice"]


@pytest.mark.asyncio
async def test_only_the_owner_saves_names(client, owner_headers, employee_headers, shop):
    r = await client.post(f"/api/products/{shop['Sugar']}/aliases", json={"alias": "khand"}, headers=employee_headers)
    assert r.status_code == 403
    r = await client.post("/api/products/nope/aliases", json={"alias": "x"}, headers=owner_headers)
    assert r.status_code == 404


# Goods sold by weight, volume and count (22 Dec 2026)
@pytest_asyncio.fixture
async def loose(client: AsyncClient, owner_headers):
    ids = {}
    for name, urdu, unit, price in [("Sugar", "چینی", "kg", 150), ("Milk", "دودھ", "litre", 220), ("Eggs", "انڈے", "dozen", 360),
                                    ("Chakki Atta", "آٹا", "kg", 120), ("Lux Soap", "صابن", "piece", 120)]:
        r = await client.post("/api/products", json={"name": name, "urdu_name": urdu, "category": "G", "unit": unit,
                                                     "buying_price": price - 20, "selling_price": price,
                                                     "current_stock": 500}, headers=owner_headers)
        ids[name] = r.json()["id"]
    return ids


@pytest.mark.asyncio
@pytest.mark.parametrize("text,product,qty", [
    ("250 gram cheeni", "Sugar", 0.25), ("ek pao cheeni", "Sugar", 0.25), ("ik paa cheeni", "Sugar", 0.25),
    ("sawa kilo cheeni", "Sugar", 1.25), ("paune do kilo cheeni", "Sugar", 1.75), ("ڈیڑھ کلو چینی", "Sugar", 1.5),
    ("ek chatank cheeni", "Sugar", 0.062), ("ek seer atta", "Chakki Atta", 1.0), ("ek mann atta", "Chakki Atta", 40.0),
    ("ek bori atta", "Chakki Atta", 50.0), ("500 ml doodh", "Milk", 0.5), ("aadha litre doodh", "Milk", 0.5),
    ("ek darjan ande", "Eggs", 1.0), ("6 ande", "Eggs", 0.5), ("ek tray ande", "Eggs", 2.5)])
async def test_weights_volumes_and_counts(client, owner_headers, loose, text, product, qty):
    res = await _say(client, owner_headers, text)
    assert _added(res, loose) == [product], res["reply"]
    assert res["cart"][0]["quantity"] == pytest.approx(qty, abs=0.001)


@pytest.mark.asyncio
@pytest.mark.parametrize("text,total", [("100 rupay ki cheeni", 100.0), ("50 ka doodh", 50.0), ("2 ande", 60.0), ("5 ande", 150.0)])
async def test_amounts_and_loose_eggs_cost_exactly_what_was_said(client, owner_headers, loose, text, total):
    res = await _say(client, owner_headers, text)
    assert res["ok"]
    assert sum(line["line_total"] for line in res["cart"]) - (res["discount"] or 0) == pytest.approx(total, abs=0.001)
    assert 0 < res["discount"] < 1  # only the paisa of rounding come off


@pytest.mark.asyncio
async def test_whole_pieces_and_wrong_units_are_refused(client, owner_headers, loose):
    res = await _say(client, owner_headers, "aadha sabun")
    assert not res["ok"] and "whole" in res["reply"] and res["cart"] == []
    res = await _say(client, owner_headers, "ek litre cheeni")
    assert not res["ok"] and "stocked in kg" in res["reply"]


def test_addresses_and_their_numbers_are_left_as_said():
    from app.services.product_matcher import correct_text
    products = [{"id": "a", "name": "Chakki Atta", "urdu_name": "آٹا", "aliases": []},
                {"id": "s", "name": "Sugar", "urdu_name": "چینی", "aliases": []}]
    text, fixes, _ = correct_text("address Chak 89/6-R gali shugar wali", products)
    assert text == "address Chak 89/6-R gali shugar wali" and fixes == []
    text, fixes, _ = correct_text("2 kilo cheenee aur 89/6-R", products)
    assert "89/6-R" in text and "2 kilo" in text
