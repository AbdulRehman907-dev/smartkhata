# Voice Customer Details Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Voice adds a new customer with every detail the form has (phone, address, old udhaar, credit limit, category), asks the new app for the phone, address and old udhaar that were left out, and can change an existing customer's phone, address, limit or category after a yes.

**Architecture:** One detail reader in `ai_service.py` (`_customer_details`) serves `_add_customer` and a new `_update_customer` handler. Two rules at the top of `_route` send "new customer" and "change a customer" sentences to those handlers without retraining the model. Questions are follow-up prompts the app answers by adding a label word and the reply to the sentence, the way ASK_AMOUNT answers are joined today; the app says in `context.can_answer` which questions it can answer, so build 6 gets none.

**Tech Stack:** FastAPI + Motor (Python 3.13, `py -3.13 -m pytest`), Flutter (`C:/Users/aar25/Flutter/flutter/bin/flutter test`), in-memory database for tests.

**Spec:** `docs/superpowers/specs/2026-12-08-voice-customer-details-design.md`

## Global Constraints

- Follow-up kinds: `ASK_PHONE`, `ASK_ADDRESS`, `ASK_OPENING_BALANCE`, asked in that order, each only when the detail was neither said nor skipped and the kind is in `context["can_answer"]` (a list of strings). Limit and category are never asked.
- The app joins an answer as `"<sentence so far> <label> <reply>"` with labels `number` (ASK_PHONE), `pata` (ASK_ADDRESS), `purana udhaar` (ASK_OPENING_BALANCE).
- Skip words: `nahi nahin nhi no none skip koi نہیں کوئی`. Stop words (app only, during these questions): `cancel`, `mansookh`, `rehne do`, `chhoro`, `stop`, `منسوخ`, `رہنے دو`, `چھوڑو`.
- Categories saved as the form saves them: `regular`, `merchant`, `farmer`, `wholesaler` (labels Regular (عام گاہک), Merchant (دکاندار), Farmer (زمیندار), Wholesaler (ہول سیلر)).
- `add_customer` and `update_customer` stay out of `EMPLOYEE_INTENTS` (owner only). `update_customer` never changes `balance_due`.
- Old udhaar or a limit above `MAX_VOICE_AMOUNT` (Rs. 1 crore) is refused with `_too_large`.
- No change to the intent model files or the training data.
- Line endings: LF for `ai_service.py`, `tests/test_voice_*.py`, `voice_reply.dart`, `test/voice_reply_test.dart`; CRLF for `voice_command_screen.dart` (edit it with the scratchpad `eol_edit.py`). New files LF.
- No commits while executing (the owner approves every commit). Never commit `smart_khata_backend/.env` or `Smart_Khata_Session_Report.docx`. Acceptance tests run on the in-memory backend only.

## Review Focus

1. An address holding a number or a filler word ("gali 4 makaan 12", "Main Bazar") stays whole: the number is neither a phone nor old udhaar, and "Main" is kept. Test in Task 1.
2. "gahak", "customer", category words and skip words never end up in the name ("naya gahak Usman dukandar hai" → "Usman"). Test in Task 1.
3. "naya number" / "nayi limit" for a known customer is a change, never a new customer; "naya customer Ali Raza ..." is never a change to Ali Raza. Test in Task 3.
4. A reply to the address question that is really a new command ("Ali ko 2 kilo cheeni udhaar di") is sent on its own, not glued onto the address. Test in Task 4.
5. The customer saved after the questions is the one on the confirm card (the token re-reads the joined sentence with the same `can_answer`). Test in Task 2.

---

### Task 1: Server — every detail of a new customer from one sentence

**Files:**
- Modify: `smart_khata_backend/app/services/ai_service.py` (`_name_from_command` line 1041, `_add_customer` line 1701, `_route` line 2601)
- Test: `smart_khata_backend/tests/test_voice_customer_details.py` (new; shop fixture: customers Ali 03001231500, Ali Raza 03211234567 owing 800, Noor Bibi 03061234500, Haji Rafiq 03081234500; supplier Hamza Traders 03111110000; helpers `_say(client, h, text, context=None)` and `_confirm`)

**Interfaces:**
- Produces: `_customer_details(text: str) -> Dict[str, Any]` with keys `name: str`, `phone: Optional[str]`, `address: Optional[str]`, `opening_balance: Optional[float]`, `credit_limit: Optional[float]`, `type: Optional[str]`. `None` = not said; `""` / `0.0` = said as none (skip word, or "limit khatam / hata do / nahi" for the limit).
- Produces: `_says_new_customer(tokens: List[str]) -> bool`.
- Produces: `_name_from_tokens(raw: List[str]) -> str`, the body of today's `_name_from_command`, which keeps its behaviour for `_add_product`.

How the reader works (the part the tests don't pin down):
- Phone: the first token `_phone_digits` accepts. A phone label (`_PHONE_WORDS`) followed by a skip word → `""`.
- Address: the raw tokens after an address label (`pata patta address adress mohalla muhalla پتہ پتا ایڈریس محلہ`), up to the next phone token (a phone label right before it goes with it; "gali number 4" stays in the address), old-udhaar label, limit label, name label (`naam name named called نام`) or category word. Drop leading/trailing `hai he ہے ka ki ke likh likho do kar karo kardo shamil add save` and trailing old-udhaar modifiers (`purana purani pehle pehla pichla پرانا پہلے پچھلا`). Only skip words left → `""`.
- Amounts: `_number_runs` outside the address span and the phone token; each goes to the nearest old-udhaar label (`udhaar udhar ادھار baqaya bakaya baqaaya بقایا بقایہ opening balance`) or limit label (`limit limt hadd had حد لمٹ لیمٹ`) within 3 tokens, the limit winning a tie ("udhaar ki hadd 5000"). An amount with no label nearby is ignored. Label + skip word → `0.0`.
- Category: `zamindar zamindaar zamidar kisan kissan farmer زمیندار کسان` → farmer; `dukandar dukaandar merchant shopkeeper دکاندار` → merchant; `wholesaler wholesale thok تھوک`, or `ہول سیلر` → wholesaler.
- Name: the words after a name label (up to the next stop), else every token outside the details, through `_name_from_tokens`, also leaving out `gahak gaahak grahak costumer`, labels, skip words and category words.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("text,expected", [
    ("naya customer Usman Ghani number 03001234567 pata Main Bazar Sahiwal pehle ka udhaar 1500 limit 5000 zamindar hai",
     {"name": "Usman Ghani", "phone": "03001234567", "address": "Main Bazar Sahiwal", "opening_balance": 1500.0, "credit_limit": 5000.0, "type": "farmer"}),
    ("new customer Usman Ghani phone 0300 1234567 address House 12 Street 4 opening balance 1500",
     {"name": "Usman Ghani", "phone": "03001234567", "address": "House 12 Street 4", "opening_balance": 1500.0, "credit_limit": None, "type": None}),
    ("نیا کسٹمر عثمان غنی نمبر 03001234567 پتہ مین بازار پرانا ادھار 1500",
     {"name": "عثمان غنی", "phone": "03001234567", "address": "مین بازار", "opening_balance": 1500.0}),
    ("naya customer Usman Ghani udhaar ki hadd 5000", {"name": "Usman Ghani", "credit_limit": 5000.0, "opening_balance": None}),
    ("naya gahak Usman dukandar hai", {"name": "Usman", "type": "merchant"}),
    ("naya customer Usman pata gali number 4 makaan 12", {"name": "Usman", "phone": None, "address": "gali number 4 makaan 12", "opening_balance": None}),
    ("naya customer Usman pandrah sau purana udhaar", {"name": "Usman", "opening_balance": 1500.0}),
    ("naya customer banao jiska naam Ahmed hai pata Gulberg", {"name": "Ahmed", "address": "Gulberg"}),
    ("naya customer Usman number nahi pata nahi purana udhaar nahi", {"name": "Usman", "phone": "", "address": "", "opening_balance": 0.0}),
])
def test_customer_details_are_read_from_the_sentence(text, expected): ...  # each expected key equals _customer_details(text)[key]

async def test_one_sentence_proposes_every_detail(...):    # first sentence above, no context -> intent add_customer, action_token,
    # confirm_message contains "Main Bazar Sahiwal", "Rs. 1500", "Rs. 5000", "زمیندار"
async def test_confirming_saves_every_detail(...):         # confirm -> GET /api/customers: phone, address, type "farmer",
    # credit_limit 5000.0, balance_due 1500.0
async def test_an_old_udhaar_too_large_is_refused(...):    # "naya customer Usman purana udhaar 5 crore" -> no action_token
async def test_a_phone_saved_for_another_customer_is_warned(...):  # "naya customer Usman Ghani 03211234567" -> action_token,
    # "Ali Raza" in confirm_message
```

- [ ] **Step 2: Run them and watch them fail**

Run: `cd smart_khata_backend && py -3.13 -m pytest tests/test_voice_customer_details.py -q -p no:cacheprovider`
Expected: FAIL (ImportError for `_customer_details`; the name keeps "pata", "udhaar", the amounts are not saved).

- [ ] **Step 3: Implement** `_name_from_tokens`, `_customer_details`, `_says_new_customer` (a new word `naya nayi naye new نیا نئی نئے` within 2 tokens before `customer customers costumer gahak gaahak grahak khata khaata account کسٹمر گاہک کھاتہ کھاتا`, not when the new word comes straight before a phone, address or limit label; or a customer noun with `add shamil register banao bana banana darj create daalo dalo شامل بناؤ بنا درج`; or `khata khaata account کھاتہ کھاتا` with `kholo khol kholna open کھولو کھول` or one of those add words). Add a rule at the top of `_route`: `_says_new_customer(cmd.tokens)` with no product lines and no `_GAVE_WORDS` → `("add_customer", False)`. `_add_customer` reads `_customer_details(cmd.text)`, keeps today's name checks (ASK_NAME, exact name refused, similar names warned), refuses amounts above `MAX_VOICE_AMOUNT` with `_too_large`, warns when another customer has the phone, lists all five details on the confirm card (a missing one shown as `نہیں`, no limit as `کوئی حد نہیں`), puts the saved values in `entities` and `plan`, and saves them with `create_customer(CustomerCreate(...))`.

- [ ] **Step 4: Run the new tests and the voice suites**

Run: `py -3.13 -m pytest tests/test_voice_customer_details.py tests/test_voice_entities.py tests/test_voice_round2.py tests/test_voice_break_findings.py tests/test_ai_intent.py tests/test_ai_nlp_ml_deep_audit.py -q -p no:cacheprovider`
Expected: all pass.

### Task 2: Server — ask for the phone, address and old udhaar left out

**Files:**
- Modify: `smart_khata_backend/app/services/ai_service.py` (`_Cmd.__init__` line 1126, `_add_customer`, `classify_and_execute_intent` line 2801)
- Test: `smart_khata_backend/tests/test_voice_customer_details.py`

**Interfaces:**
- Consumes: `_customer_details` from Task 1.
- Produces: `_Cmd.can_answer: Set[str]`, set in `classify_and_execute_intent` from `context["can_answer"]` (only when it is a list; only its strings).
- Produces: the follow-up kinds `ASK_PHONE`, `ASK_ADDRESS`, `ASK_OPENING_BALANCE` with replies in the existing style (Urdu, English in brackets, the customer's name, how to skip).

- [ ] **Step 1: Write the failing tests** (`CAN = {"can_answer": ["ASK_PHONE", "ASK_ADDRESS", "ASK_OPENING_BALANCE"]}`)

```python
async def test_the_missing_details_are_asked_one_at_a_time(...):
    # "naya customer Usman Ghani" + CAN -> follow_up_prompt "ASK_PHONE", no action_token, "Usman Ghani" in reply
    # + " number 03001234567" -> "ASK_ADDRESS"; + " pata Main Bazar" -> "ASK_OPENING_BALANCE";
    # + " purana udhaar 1500" -> action_token; confirm -> saved phone "03001234567", address "Main Bazar", balance_due 1500.0
async def test_nahi_skips_a_question(...):
    # "naya customer Usman Ghani number nahi pata nahi purana udhaar nahi" + CAN -> action_token, entities phone "",
    # address "", opening_balance 0.0; the same in Urdu ("... نمبر نہیں پتہ نہیں پرانا ادھار نہیں") -> action_token
async def test_details_said_at_once_are_not_asked_again(...):
    # "naya customer Usman Ghani 03001234567 pata Main Bazar udhaar 1500" + CAN -> action_token straight away
async def test_an_older_app_gets_no_questions(...):        # "naya customer Usman Ghani", no context -> action_token
async def test_no_name_is_still_asked_first(...):          # "naya customer add karo" + CAN -> "ASK_NAME"
```

- [ ] **Step 2: Run them and watch them fail**

Run: `py -3.13 -m pytest tests/test_voice_customer_details.py -q -p no:cacheprovider`
Expected: the question tests FAIL (action_token at once, no follow_up_prompt); the older-app and name tests pass (they guard today's behaviour).

- [ ] **Step 3: Implement** `can_answer` and, in `_add_customer` after the name checks and before the confirm card, the three questions in order.

- [ ] **Step 4: Run the new tests and the voice suites** (same command as Task 1 Step 4). Expected: all pass.

### Task 3: Server — change an existing customer

**Files:**
- Modify: `smart_khata_backend/app/services/ai_service.py` (`MUTATING_INTENTS` line 38, `_HANDLERS` line 2512, `_route`, new `_update_customer` beside `_add_customer`)
- Modify: `smart_khata_backend/tests/test_voice_round2.py:904-911` (`test_a_new_number_said_for_a_customer_is_not_dialled_as_the_old_one`: voice now changes numbers)
- Test: `smart_khata_backend/tests/test_voice_customer_details.py`

**Interfaces:**
- Consumes: `_customer_details`, `_says_new_customer` from Task 1.
- Produces: `_update_customer(cmd: _Cmd) -> Dict[str, Any]` (intent `update_customer`), plan `{"customer_id": id, <changed fields>: new values}`, saved with `update_customer(id, CustomerUpdate(...))`.
- Produces: `_changes_a_customer(cmd: _Cmd, has_lines: bool) -> bool`, checked first in `_route`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("text,field,new", [
    ("Ali Raza ka number 03001234567 likh do", "phone", "03001234567"),
    ("Ali Raza ka naya number 0300 1234567 hai", "phone", "03001234567"),
    ("Noor Bibi ka pata Main Bazar Sahiwal hai", "address", "Main Bazar Sahiwal"),
    ("Ali Raza ki limit 5000 kar do", "credit_limit", 5000.0),
    ("Haji Rafiq ki udhaar ki hadd 3000", "credit_limit", 3000.0),
    ("Haji Rafiq ko zamindar likh do", "type", "farmer"),
])
async def test_a_known_customers_detail_changes_after_yes(...):
    # intent update_customer, action_token; confirm -> GET customer[field] == new; balance_due unchanged
async def test_the_card_shows_old_and_new(...):            # "Ali Raza ka number 03001234567 likh do" -> confirm_message
    # contains "03211234567" and "03001234567"
async def test_two_details_change_together(...):           # "Ali Raza ka number 03001234567 aur pata Gulberg likh do"
async def test_the_limit_can_be_removed(...):              # limit set to 5000 first; "Ali Raza ki limit khatam kar do" -> 0.0
async def test_nothing_to_change_saves_nothing(...):       # "Ali Raza ka number 03211234567 hai" -> no action_token
async def test_questions_are_not_changes(...):             # "Ali Raza ka number kya hai" -> call_customer with phone_url;
    # "Ali Raza ki limit kitni hai" -> intent != "update_customer", no action_token
async def test_naya_customer_with_a_known_name_is_not_a_change(...):
    # "naya customer Ali Raza number 03001234567" -> add_customer, no action_token; Ali Raza's phone still 03211234567
async def test_old_udhaar_is_never_changed_by_voice(...):  # "Ali Raza ka purana udhaar 1500 hai" -> intent != "update_customer";
    # "Ali Raza ka number 03001234567 aur udhaar 1500 likh do" -> confirm -> phone changed, balance_due still 800.0
async def test_a_phone_saved_for_another_customer_is_warned_on_change(...):  # "Noor Bibi ka number 03211234567 likh do"
    # -> action_token, "Ali Raza" in confirm_message
async def test_a_supplier_is_not_changed_as_a_customer(...):  # "Hamza Traders ka number 03009998887 likh do" -> not update_customer
async def test_an_employee_cannot_change_a_customer(...):  # employee_headers, "Ali Raza ki limit 5000 kar do" -> refused True
```

`test_voice_round2.py:904`: rename to `test_a_new_number_said_for_a_customer_is_offered_as_a_change_not_dialled`; assert intent `update_customer`, an action_token, no `phone_url`, and "03001231500" and "03009998887" in `confirm_message`. Keep the `03001231500 ko call karo` half as it is.

- [ ] **Step 2: Run them and watch them fail**

Run: `py -3.13 -m pytest tests/test_voice_customer_details.py tests/test_voice_round2.py -q -p no:cacheprovider`
Expected: the change tests FAIL (intent call_customer / add_customer / unknown, no action_token); the question, supplier and udhaar-only tests pass (guards).

- [ ] **Step 3: Implement.** `_changes_a_customer`: no product lines, not `_says_new_customer`, not a question (`_QUESTION` words or an English question start), no `_GAVE_WORDS` or `becho bech sell`, the name words (from `_customer_details(...)["name"]`) match a customer at least as well as any supplier or employee, and at least one of: a non-empty phone with a phone label, a non-empty address, a limit, a category with a change word (`likh likho kar karo kardo badal badlo bana banao change update set hai ہے لکھ لکھو کر کرو بدل بدلو بنا بناؤ`). `_update_customer`: match the customer on the name words only (no phones); ask which one on a tie; compare each said detail with the saved one; nothing different → say so, no confirm; refuse a limit above `MAX_VOICE_AMOUNT`; warn when another customer has the phone; the card shows old → new for each change, plus a line that old udhaar is not changed by voice when an udhaar amount was said.

- [ ] **Step 4: Run the whole backend suite and the voice probe**

Run: `py -3.13 -m pytest -q -p no:cacheprovider`, then `PYTHONIOENCODING=utf-8 py -3.13 <scratchpad>/voice_probe.py` before and after the change.
Expected: all pass (450 + the new tests); the probe shows no mismatch that was not there before.

### Task 4: App — answer the questions and say which ones it can answer

**Files:**
- Modify: `smart_khata_app/lib/core/voice_reply.dart`
- Modify: `smart_khata_app/lib/screens/voice_command_screen.dart` (`_sendTextCommand` lines 311-393)
- Test: `smart_khata_app/test/voice_reply_test.dart`
- Test: `smart_khata_app/test/voice_customer_questions_test.dart` (new)

**Interfaces:**
- Consumes: the follow-up kinds and `context.can_answer` from Task 2.
- Produces (in `voice_reply.dart`): `const customerDetailQuestions = ['ASK_PHONE', 'ASK_ADDRESS', 'ASK_OPENING_BALANCE'];`, `looksLikeFollowUpAnswer(String text, String? kind)` extended to those kinds, `String joinFollowUp(String base, String reply, String? kind)`, `bool stopsQuestions(String text)`.

- [ ] **Step 1: Write the failing tests**

```dart
// voice_reply_test.dart, group 'Answer to a customer detail question'
// ASK_PHONE accepts '03001234567', '0300 1234567', '0300-1234567', 'nahi', 'koi nahi', 'نہیں'; rejects '2 kilo chawal becho', 'Ali ka khata batao', '500', ''
// ASK_ADDRESS accepts 'Main Bazar Sahiwal', 'gali 4 makaan 12', 'House 12 Street 4 Gulberg Lahore', 'مین بازار ساہیوال', 'nahi';
//   rejects 'Ali ko 2 kilo cheeni udhaar di', 'aaj ki sale kitni hui', 'Ali ka khata batao', '', 13 words
// ASK_OPENING_BALANCE accepts '1500', 'pandrah sau', '1500 udhaar hai', '1500 rupay', 'nahi', 'koi udhaar nahi', 'نہیں'; rejects '2 kilo chawal becho', ''
// joinFollowUp('naya customer Usman', '03001234567', 'ASK_PHONE') == 'naya customer Usman number 03001234567'
//   ASK_ADDRESS -> '... pata Main Bazar'; ASK_OPENING_BALANCE -> '... purana udhaar 1500'; ASK_AMOUNT -> '... 500'
// stopsQuestions: 'cancel', 'cancel karo', 'rehne do', 'mansookh', 'منسوخ', 'chhoro' -> true; 'nahi', 'Main Bazar', '1500' -> false

// voice_customer_questions_test.dart (MockClient for /api/ai/intent, scripted replies; pump(), never pumpAndSettle: the mic pulses)
testWidgets('every request says which questions the app can answer')  // body['context']['can_answer'] == customerDetailQuestions
testWidgets('an answer is added to the sentence with the question word')
  // 'naya customer Usman Ghani' -> ASK_PHONE; '03001234567' -> text 'naya customer Usman Ghani number 03001234567'
  // -> ASK_ADDRESS; 'Main Bazar' -> text '... number 03001234567 pata Main Bazar'
testWidgets('nahi answers a question')                // after ASK_PHONE, 'nahi' -> text '... number nahi'
testWidgets('cancel stops the questions without sending')  // after ASK_PHONE, 'cancel' -> no request; then 'Ali ka khata batao' is sent alone
```

- [ ] **Step 2: Run them and watch them fail**

Run: `cd smart_khata_app && C:/Users/aar25/Flutter/flutter/bin/flutter test test/voice_reply_test.dart test/voice_customer_questions_test.dart`
Expected: FAIL (`joinFollowUp`, `stopsQuestions`, `customerDetailQuestions` undefined).

- [ ] **Step 3: Implement.** In `_sendTextCommand`: while one of these questions is pending, `stopsQuestions` clears the question and says "منسوخ کر دیا گیا۔" without sending; the join uses `joinFollowUp`; a follow-up kind in `{ASK_AMOUNT, ASK_NAME, ...customerDetailQuestions}` is remembered; the request body sends `'context': {...?_conversationContext, 'can_answer': customerDetailQuestions}`.

- [ ] **Step 4: Run the app suite, the analyzer and the acceptance suite**

Run: `flutter test`, `flutter analyze`, then the acceptance suite on the in-memory backend (`backend-memory` launch config, `py -3.13 scripts/acceptance_test.py`).
Expected: all app tests pass; analyze reports no issues; acceptance 97 passed, 0 failed, 1 manual.
