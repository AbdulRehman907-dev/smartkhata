"""Voice adds a new customer with every detail the form has (the owner's request, 8 Dec 2026).

Before, voice kept only the name and the phone number: 'naya customer Usman Ghani pehle ka udhaar 1500' offered a
customer called 'Usman Ghani pehle udhaar' and the Rs. 1500 was lost; '... pata Main Bazar Sahiwal' gave the name
'Usman Ghani pata Bazar Sahiwal'.
"""
import pytest  # type: ignore
import pytest_asyncio  # type: ignore
from httpx import AsyncClient  # type: ignore

from app.services.ai_service import _customer_details

PRODUCTS = [("Sugar", "چینی", "kg", 150, 100), ("Atta", "آٹا", "kg", 120, 200)]  # name, Urdu, unit, price, stock
CUSTOMERS = [("Ali", "03001231500", 1200), ("Ali Raza", "03211234567", 800), ("Noor Bibi", "03061234500", 400),
             ("Haji Rafiq", "03081234500", 2500)]  # name, phone, old udhaar
FULL = ("naya customer Usman Ghani number 03001234567 pata Main Bazar Sahiwal pehle ka udhaar 1500 limit 5000 "
        "zamindar hai")


@pytest_asyncio.fixture
async def shop(client: AsyncClient, owner_headers):
    h, ids = owner_headers, {}
    for name, urdu, unit, price, stock in PRODUCTS:
        r = await client.post("/api/products", json={"name": name, "urdu_name": urdu, "category": "G", "unit": unit,
                                                     "buying_price": price * 0.8, "selling_price": price,
                                                     "current_stock": stock}, headers=h)
        assert r.status_code == 200, r.text
        ids[name] = r.json()["id"]
    for name, phone, owed in CUSTOMERS:
        r = await client.post("/api/customers", json={"name": name, "phone": phone, "opening_balance": owed}, headers=h)
        assert r.status_code in (200, 201), r.text
        ids[name] = r.json()["id"]
    r = await client.post("/api/suppliers", json={"name": "Hamza Traders", "phone": "03111110000"}, headers=h)
    assert r.status_code == 200, r.text
    ids["Hamza Traders"] = r.json()["id"]
    return ids


async def _say(client, h, text, context=None):
    body = {"text": text} if context is None else {"text": text, "context": context}
    r = await client.post("/api/ai/intent", json=body, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _confirm(client, h, res):
    return await client.post("/api/ai/confirm", json={"action_token": res["action_token"]}, headers=h)


async def _customer(client, h, name):
    return next(c for c in (await client.get("/api/customers", headers=h)).json() if c["name"] == name)


# ── Reading the details ───────────────────────────────────────────────────────
DETAILS = [
    (FULL, {"name": "Usman Ghani", "phone": "03001234567", "address": "Main Bazar Sahiwal", "opening_balance": 1500.0,
            "credit_limit": 5000.0, "type": "farmer"}),
    ("new customer Usman Ghani phone 0300 1234567 address House 12 Street 4 opening balance 1500",
     {"name": "Usman Ghani", "phone": "03001234567", "address": "House 12 Street 4", "opening_balance": 1500.0,
      "credit_limit": None, "type": None}),
    ("نیا کسٹمر عثمان غنی نمبر 03001234567 پتہ مین بازار پرانا ادھار 1500",
     {"name": "عثمان غنی", "phone": "03001234567", "address": "مین بازار", "opening_balance": 1500.0}),
    ("naya customer Usman Ghani udhaar ki hadd 5000", {"name": "Usman Ghani", "credit_limit": 5000.0,
                                                       "opening_balance": None}),
    ("naya gahak Usman dukandar hai", {"name": "Usman", "type": "merchant"}),
    ("naya customer Usman pata gali number 4 makaan 12", {"name": "Usman", "phone": None,
                                                          "address": "gali number 4 makaan 12", "opening_balance": None}),
    ("naya customer Usman pandrah sau purana udhaar", {"name": "Usman", "opening_balance": 1500.0}),
    ("naya customer banao jiska naam Ahmed hai pata Gulberg", {"name": "Ahmed", "address": "Gulberg"}),
    ("naya customer Usman number nahi pata nahi purana udhaar nahi", {"name": "Usman", "phone": "", "address": "",
                                                                      "opening_balance": 0.0}),
]


@pytest.mark.parametrize("text,expected", DETAILS)
def test_customer_details_are_read_from_the_sentence(text, expected):
    got = _customer_details(text)
    assert {k: got[k] for k in expected} == expected, got


# ── A new customer said in one sentence ───────────────────────────────────────
@pytest.mark.asyncio
async def test_one_sentence_proposes_every_detail(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, FULL)
    assert res["intent"] == "add_customer" and res.get("action_token"), res["reply"]
    for shown in ("Main Bazar Sahiwal", "Rs. 1500", "Rs. 5000", "زمیندار"):
        assert shown in res["confirm_message"], (shown, res["confirm_message"])


@pytest.mark.asyncio
async def test_confirming_saves_every_detail(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    res = await _say(client, h, FULL)
    done = await _confirm(client, h, res)
    assert done.status_code == 200, done.text
    c = await _customer(client, h, "Usman Ghani")
    assert (c["phone"], c["address"], c["type"], c["credit_limit"], c["balance_due"]) == \
        ("03001234567", "Main Bazar Sahiwal", "farmer", 5000.0, 1500.0)


@pytest.mark.asyncio
async def test_an_old_udhaar_too_large_is_refused(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "naya customer Usman purana udhaar 5 crore")
    assert res["intent"] == "add_customer" and not res.get("action_token"), res["reply"]


@pytest.mark.asyncio
async def test_a_phone_saved_for_another_customer_is_warned(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "naya customer Usman Ghani 03211234567")
    assert res.get("action_token") and "Ali Raza" in res["confirm_message"], res["reply"]


# ── Questions for the details left out (the new app says which it can answer) ──
CAN = {"can_answer": ["ASK_PHONE", "ASK_ADDRESS", "ASK_OPENING_BALANCE"]}


@pytest.mark.asyncio
async def test_the_missing_details_are_asked_one_at_a_time(client: AsyncClient, owner_headers, shop):
    h, text = owner_headers, "naya customer Usman Ghani"
    res = await _say(client, h, text, CAN)
    assert res.get("follow_up_prompt") == "ASK_PHONE" and not res.get("action_token"), res["reply"]
    assert "Usman Ghani" in res["reply"]
    for answer, question in ((" number 03001234567", "ASK_ADDRESS"), (" pata Main Bazar", "ASK_OPENING_BALANCE")):
        text += answer  # the app adds the question's word and the answer to the sentence
        res = await _say(client, h, text, CAN)
        assert res.get("follow_up_prompt") == question and not res.get("action_token"), (text, res["reply"])
    text += " purana udhaar 1500"
    res = await _say(client, h, text, CAN)
    assert res.get("action_token") and res.get("follow_up_prompt") is None, res["reply"]
    assert "Main Bazar" in res["confirm_message"] and "Rs. 1500" in res["confirm_message"], res["confirm_message"]
    done = await _confirm(client, h, res)  # the customer saved is the one on the card
    assert done.status_code == 200, done.text
    c = await _customer(client, h, "Usman Ghani")
    assert (c["phone"], c["address"], c["balance_due"]) == ("03001234567", "Main Bazar", 1500.0)


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["naya customer Usman Ghani number nahi pata nahi purana udhaar nahi",
                                  "نیا کسٹمر عثمان غنی نمبر نہیں پتہ نہیں پرانا ادھار نہیں"])
async def test_nahi_skips_a_question(client: AsyncClient, owner_headers, shop, text):
    res = await _say(client, owner_headers, text, CAN)
    assert res.get("action_token") and res.get("follow_up_prompt") is None, res["reply"]
    e = res["entities"]
    assert (e["phone"], e["address"], e["opening_balance"]) == ("", "", 0.0)


@pytest.mark.asyncio
async def test_details_said_at_once_are_not_asked_again(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "naya customer Usman Ghani 03001234567 pata Main Bazar udhaar 1500", CAN)
    assert res.get("action_token") and res.get("follow_up_prompt") is None, res["reply"]


@pytest.mark.asyncio
async def test_an_older_app_gets_no_questions(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "naya customer Usman Ghani")
    assert res.get("action_token") and res.get("follow_up_prompt") is None, res["reply"]


@pytest.mark.asyncio
async def test_only_the_questions_the_app_can_answer_are_asked(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    not_a_list = await _say(client, h, "naya customer Usman Ghani", {"can_answer": "ASK_PHONE"})
    assert not_a_list.get("action_token") and not_a_list.get("follow_up_prompt") is None, not_a_list["reply"]
    some = await _say(client, h, "naya customer Usman Ghani", {"can_answer": [1, None, "ASK_ADDRESS"]})
    assert some.get("follow_up_prompt") == "ASK_ADDRESS", some["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["naya customer add karo", "نیا کسٹمر ایڈ کرو", "نیا گاہک بناؤ", "نیا کسٹمر شامل کرو",
                                  "نیا کھاتہ کھولو"])
async def test_no_name_is_still_asked_first(client: AsyncClient, owner_headers, shop, text):
    """On the phone (build 7) 'نیا کسٹمر ایڈ کرو' asked for the phone number of a customer named 'ایڈ' (add)."""
    res = await _say(client, owner_headers, text, CAN)
    assert res.get("follow_up_prompt") == "ASK_NAME", res["reply"]


@pytest.mark.parametrize("answer", ["300ز", "0300 12", "۰۳۰۰"])
async def test_a_phone_number_not_heard_in_full_is_asked_again(client: AsyncClient, owner_headers, shop, answer):
    """On the phone the answer to 'what is Ali's number' was heard as '300ز': it went unknown and the question was lost.
    The app now sends it as the answer ('... number 300ز'); the server says the number was not clear and asks again."""
    res = await _say(client, owner_headers, f"نیا کسٹمر عثمان number {answer}", CAN)
    assert res.get("follow_up_prompt") == "ASK_PHONE" and not res.get("action_token"), res["reply"]
    assert "0300 1234567" in res["reply"] and res["entities"]["name"] == "عثمان", res["reply"]


SPOKEN_PHONES = [
    "zero three double zero one two three four five six seven",          # English
    "زیرو تھری ڈبل زیرو ون ٹو تھری فور فائیو سکس سیون",                  # English heard in Urdu script
    "sifar teen sifar sifar ek do teen char panch chay saat",            # Roman Urdu
    "صفر تین صفر صفر ایک دو تین چار پانچ چھ سات",                         # Urdu
    "sifar tinn double sifar ikk do tinn chaar panj chhe satt",          # Punjabi
    "صفر تن ڈبل صفر اک دو تن چار پنج چھ ست",                              # Punjabi (Shahmukhi)
    "zero three double zero 1234567",                                    # words then digits
]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", SPOKEN_PHONES)
async def test_a_phone_number_said_in_words_is_the_number(client: AsyncClient, owner_headers, shop, answer):
    """On the phone (build 7) 'zero three double zero ...' could not be given as the number."""
    res = await _say(client, owner_headers, f"naya customer Usman Ghani number {answer}", CAN)
    assert res["entities"]["phone"] == "03001234567", res["reply"]
    assert res.get("follow_up_prompt") == "ASK_ADDRESS", res["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer, address", [
    # 15 Dec: "ek sau ikasi bata 2 x block lahore" is house 181/2; a spoken house number is saved as one
    ("ek sau ikasi bata 2 x block lahore", "181/2 x block lahore"),
    ("ek sau ikyasi bata do X Block Lahore", "181/2 X Block Lahore"),
    ("ایک سو اکیاسی بٹا دو ایکس بلاک لاہور", "181/2 ایکس بلاک لاہور"),
    ("ایک سو اکیاسی بتا دو ایکس بلاک لاہور", "181/2 ایکس بلاک لاہور"),
    ("181 بٹا 2 ایکس بلاک لاہور", "181/2 ایکس بلاک لاہور"),
    ("181 by 2 X Block Lahore", "181/2 X Block Lahore"),
    ("181 / 2 X Block Lahore", "181/2 X Block Lahore"),
    ("181/2 X Block Lahore", "181/2 X Block Lahore"),
    ("مکان نمبر ایک سو اکیاسی بٹا دو ماڈل ٹاؤن لاہور", "مکان نمبر 181/2 ماڈل ٹاؤن لاہور"),
    ("house number do sau paanch Model Town", "house number 205 Model Town"),
    ("gali number paanch Main Bazar", "gali number 5 Main Bazar"),
    # place names made of number words, and "by" in words, stay as said
    ("Teen Talwar Karachi", "Teen Talwar Karachi"),
    ("Do Darwaza Sahiwal", "Do Darwaza Sahiwal"),
    ("دو دروازہ ساہیوال", "دو دروازہ ساہیوال"),
    ("Chak 89/6-R", "Chak 89/6-R"),
    ("near the mosque by the canal", "near the mosque by the canal"),
])
async def test_a_spoken_house_number_is_saved_as_digits(client: AsyncClient, owner_headers, shop, answer, address):
    res = await _say(client, owner_headers, f"نیا کسٹمر ایڈ کرو عبداللہ number 03006945907 pata {answer}", CAN)
    assert res["entities"]["address"] == address, res["reply"]
    assert res["entities"]["name"] == "عبداللہ" and res["entities"]["phone"] == "03006945907", res["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["ز3006945907", "ز 3006945907", "ز 300 6945907", "3006945907", "300 6945907"])
async def test_zero_heard_as_ze_or_left_out_is_still_the_number(client: AsyncClient, owner_headers, shop, answer):
    """On the phone (build 8, 15 Dec) 'zero three double zero six nine four five nine zero seven' came out as
    'ز3006945907': the Urdu recogniser writes the first 'zero' as the letter ز. Some leave it out altogether."""
    res = await _say(client, owner_headers, f"نیا کسٹمر ایڈ کرو عبداللہ number {answer}", CAN)
    assert res["entities"]["phone"] == "03006945907", res["reply"]
    assert res.get("follow_up_prompt") == "ASK_ADDRESS" and res["entities"]["name"] == "عبداللہ", res["reply"]


@pytest.mark.asyncio
async def test_part_of_a_number_with_zero_heard_as_ze_is_asked_again(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "نیا کسٹمر ایڈ کرو عبداللہ number ز300", CAN)
    assert res.get("follow_up_prompt") == "ASK_PHONE" and "0300 1234567" in res["reply"], res["reply"]
    assert res["entities"]["name"] == "عبداللہ", res["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["zero three double zero", "صفر تین ڈبل صفر", "sifar tinn sifar sifar"])
async def test_part_of_a_number_said_in_words_is_asked_again(client: AsyncClient, owner_headers, shop, answer):
    res = await _say(client, owner_headers, f"naya customer Usman Ghani number {answer}", CAN)
    assert res.get("follow_up_prompt") == "ASK_PHONE" and "0300 1234567" in res["reply"], res["reply"]


@pytest.mark.parametrize("text", ["Ali ko do kilo cheeni do", "teen packet doodh", "Ali ne ek hazaar diye",
                                  "do do kilo chawal aur cheeni"])
def test_number_words_in_other_commands_stay_words(text):
    """Only number words said as a phone number become digits: 'do' is still 'give' and an amount stays an amount."""
    from app.services.ai_service import _spoken_phone
    assert _spoken_phone(text) == text


START_LANGS = [
    ("add new customer Usman Ghani", "Usman Ghani"),                     # English
    ("add a new customer named Usman Ghani", "Usman Ghani"),
    ("new customer Usman Ghani", "Usman Ghani"),
    ("open a new account for Usman Ghani", "Usman Ghani"),
    ("navaan gahak Usman Ghani", "Usman Ghani"),                         # Punjabi
    ("nawan customer Usman Ghani bana do", "Usman Ghani"),
    ("نواں گاہک عثمان غنی", "عثمان غنی"),
    ("نواں کسٹمر عثمان غنی بناؤ", "عثمان غنی"),
    ("ایڈ نیو کسٹمر عثمان غنی", "عثمان غنی"),                           # English "new" heard in Urdu script
    ("Usman Ghani da navaan khaata khol do", "Usman Ghani"),            # Punjabi "da" (of) is not the name
    ("عثمان غنی دا نواں کھاتہ کھولو", "عثمان غنی"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("text,name", START_LANGS)
async def test_new_customer_questions_start_in_english_and_punjabi(client: AsyncClient, owner_headers, shop, text, name):
    res = await _say(client, owner_headers, text, CAN)
    assert res["intent"] == "add_customer", res["reply"]
    assert res.get("follow_up_prompt") == "ASK_PHONE" and res["entities"]["name"] == name, res["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["add new customer", "add a customer", "navaan gahak banao", "نواں گاہک بناؤ",
                                  "نواں کھاتہ کھولو"])
async def test_no_name_is_asked_first_in_english_and_punjabi(client: AsyncClient, owner_headers, shop, text):
    res = await _say(client, owner_headers, text, CAN)
    assert res.get("follow_up_prompt") == "ASK_NAME", res["reply"]


@pytest.mark.asyncio
@pytest.mark.parametrize("start,answers", [
    ("add new customer Usman Ghani", ("03001234567", "Main Bazar Sahiwal", "1500 rupees")),
    ("navaan gahak Usman Ghani", ("sifar tinn sifar sifar ikk do tinn chaar panj chhe satt", "Main Bazar Sahiwal",
                                  "1500")),
])
async def test_the_whole_question_round_in_english_and_punjabi(client: AsyncClient, owner_headers, shop, start, answers):
    h, text = owner_headers, start
    res = await _say(client, h, text, CAN)
    for label, answer in zip(("number", "pata", "purana udhaar"), answers):
        text += f" {label} {answer}"  # what the app sends after each answer
        res = await _say(client, h, text, CAN)
    assert res.get("action_token") and res.get("follow_up_prompt") is None, (text, res["reply"])
    e = res["entities"]
    assert (e["phone"], e["address"], e["opening_balance"]) == ("03001234567", "Main Bazar Sahiwal", 1500.0), e


@pytest.mark.asyncio
@pytest.mark.parametrize("skip", ["no", "none", "nai", "naheen", "نئیں", "کوئی نئیں"])
async def test_english_and_punjabi_no_skips_a_question(client: AsyncClient, owner_headers, shop, skip):
    res = await _say(client, owner_headers, f"add new customer Usman Ghani number {skip}", CAN)
    assert res.get("follow_up_prompt") == "ASK_ADDRESS" and res["entities"]["phone"] == "", res["reply"]


@pytest.mark.parametrize("text", ["نیا کسٹمر ایڈ کرو عثمان", "نیا گاہک عثمان بناؤ"])
def test_the_name_said_with_a_command_word_is_only_the_name(text):
    from app.services.ai_service import _customer_details
    assert _customer_details(text)["name"] == "عثمان"


# ── Changing an existing customer (owner only; old udhaar never changes this way) ──
CHANGES = [
    ("Ali Raza ka number 03001234567 likh do", "phone", "03001234567"),
    ("Ali Raza ka naya number 0300 1234567 hai", "phone", "03001234567"),
    ("Noor Bibi ka pata Main Bazar Sahiwal hai", "address", "Main Bazar Sahiwal"),
    ("Ali Raza ki limit 5000 kar do", "credit_limit", 5000.0),
    ("Haji Rafiq ki udhaar ki hadd 3000", "credit_limit", 3000.0),
    ("Haji Rafiq ko zamindar likh do", "type", "farmer"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("text,field,new", CHANGES)
async def test_a_known_customers_detail_changes_after_yes(client: AsyncClient, owner_headers, shop, text, field, new):
    h = owner_headers
    name = max((n for n, _, _ in CUSTOMERS if text.startswith(n + " ")), key=len)
    before = await _customer(client, h, name)
    res = await _say(client, h, text)
    assert res["intent"] == "update_customer" and res.get("action_token"), res["reply"]
    done = await _confirm(client, h, res)
    assert done.status_code == 200, done.text
    after = await _customer(client, h, name)
    assert after[field] == new and after["balance_due"] == before["balance_due"], after


@pytest.mark.asyncio
async def test_the_card_shows_old_and_new(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "Ali Raza ka number 03001234567 likh do")
    assert "03211234567" in res["confirm_message"] and "03001234567" in res["confirm_message"], res["confirm_message"]


@pytest.mark.asyncio
async def test_two_details_change_together(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    res = await _say(client, h, "Ali Raza ka number 03001234567 aur pata Gulberg likh do")
    assert res["intent"] == "update_customer" and res.get("action_token"), res["reply"]
    assert (await _confirm(client, h, res)).status_code == 200
    c = await _customer(client, h, "Ali Raza")
    assert (c["phone"], c["address"]) == ("03001234567", "Gulberg")


@pytest.mark.asyncio
async def test_the_limit_can_be_removed(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    first = await _say(client, h, "Ali Raza ki limit 5000 kar do")
    assert (await _confirm(client, h, first)).status_code == 200
    res = await _say(client, h, "Ali Raza ki limit khatam kar do")
    assert res["intent"] == "update_customer" and res.get("action_token"), res["reply"]
    assert (await _confirm(client, h, res)).status_code == 200
    assert (await _customer(client, h, "Ali Raza"))["credit_limit"] == 0.0


@pytest.mark.asyncio
async def test_nothing_to_change_saves_nothing(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "Ali Raza ka number 03211234567 hai")
    assert not res.get("action_token"), res["reply"]


@pytest.mark.asyncio
async def test_questions_are_not_changes(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    number = await _say(client, h, "Ali Raza ka number kya hai")
    assert number["intent"] == "call_customer" and number.get("phone_url"), number["reply"]
    limit = await _say(client, h, "Ali Raza ki limit kitni hai")
    assert limit["intent"] != "update_customer" and not limit.get("action_token"), limit["reply"]


@pytest.mark.asyncio
async def test_naya_customer_with_a_known_name_is_not_a_change(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    res = await _say(client, h, "naya customer Ali Raza number 03001234567")
    assert res["intent"] == "add_customer" and not res.get("action_token"), res["reply"]  # the name is taken
    assert (await _customer(client, h, "Ali Raza"))["phone"] == "03211234567"


@pytest.mark.asyncio
async def test_old_udhaar_is_never_changed_by_voice(client: AsyncClient, owner_headers, shop):
    h = owner_headers
    only = await _say(client, h, "Ali Raza ka purana udhaar 1500 hai")
    assert only["intent"] != "update_customer", only["reply"]
    res = await _say(client, h, "Ali Raza ka number 03001234567 aur udhaar 1500 likh do")
    assert res["intent"] == "update_customer" and res.get("action_token"), res["reply"]
    assert (await _confirm(client, h, res)).status_code == 200
    c = await _customer(client, h, "Ali Raza")
    assert (c["phone"], c["balance_due"]) == ("03001234567", 800.0)


@pytest.mark.asyncio
async def test_a_phone_saved_for_another_customer_is_warned_on_change(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "Noor Bibi ka number 03211234567 likh do")
    assert res["intent"] == "update_customer" and res.get("action_token"), res["reply"]
    assert "Noor Bibi" in res["confirm_message"] and "Ali Raza" in res["confirm_message"], res["confirm_message"]


@pytest.mark.asyncio
async def test_a_supplier_is_not_changed_as_a_customer(client: AsyncClient, owner_headers, shop):
    res = await _say(client, owner_headers, "Hamza Traders ka number 03009998887 likh do")
    assert res["intent"] != "update_customer" and not res.get("action_token"), res["reply"]


@pytest.mark.asyncio
async def test_an_employee_cannot_change_a_customer(client: AsyncClient, owner_headers, employee_headers, shop):
    res = await _say(client, employee_headers, "Ali Raza ki limit 5000 kar do")
    assert res.get("refused") is True and not res.get("action_token"), res
