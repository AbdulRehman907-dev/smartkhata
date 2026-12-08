# Voice: new customers with all their details, and changes to existing customers

Short design, 8 Dec 2026. Server voice engine plus the app's voice screen.

## Why

Voice can add a customer today, but it keeps only the name and the phone number. Anything else said is stuck onto
the name and amounts are lost. "naya customer Usman Ghani pehle ka udhaar 1500" offers to save a customer called
"Usman Ghani pehle udhaar" with no balance; "...pata Main Bazar Sahiwal" gives the name "Usman Ghani pata Bazar
Sahiwal". On 8 Dec 2026 the owner asked for voice to add new customers and fill in their details.

## Decided by the owner (8 Dec 2026)

1. **New customers:** say as much as you like in one sentence. The app then asks only for the phone, address and old
   udhaar that were left out, one question at a time. "nahi" skips a question. Credit limit and category are kept
   when said, but never asked for.
2. **Existing customers:** voice can change a customer's phone, address, credit limit or category, after showing the
   change and waiting for yes. Old udhaar is never changed this way: a balance moves only through sales and payments.

## Approaches considered

- **A. One detail reader on the server, rules for "change", answers joined to the sentence (chosen).** One function
  reads every detail from a sentence and serves both new and existing customers. The answer to a question is added to
  the sentence with the question's word in front ("... number 0300...", "... pata Main Bazar") and the whole sentence
  is read again, the way answers to "kitne paise?" are added today. Nothing is kept on the server between questions,
  and the 60-second confirm token already carries the sentence.
- **B. Retrain the intent model with a "change customer" label.** Rejected: it needs new training data and changes
  the model's reported accuracy, while rules decide these sentences reliably (a known customer, a detail word, a value).
- **C. The server keeps a half-filled customer between questions.** Rejected: stored state with expiry and a new token
  type, for what joining the sentence already does.

## New customer (details are my call)

Details read from the sentence:

| Detail | Said as |
|---|---|
| Phone | an 11-digit mobile number (03...), however it is spoken |
| Address | the words after "pata / address / mohalla / پتہ" up to the next detail; "hai", "likh do" at the end are dropped; a number inside stays ("gali 4") |
| Old udhaar | an amount said with "udhaar / baqaya / purana / pehle ka / opening balance / ادھار / بقایا" |
| Credit limit | an amount said with "limit / hadd / حد" ("udhaar ki hadd 5000" is a limit, not old udhaar) |
| Category | zamindar / kisan / farmer: Farmer; dukandar / merchant: Merchant; wholesaler / thok: Wholesaler; otherwise Regular |
| Name | the remaining words, as today ("naam / named" may come before it) |

Questions, in this order, each only when that detail was neither said nor skipped:

1. "Usman Ghani ka phone number kya hai? (Na ho to 'nahi' bolein.)"
2. "Usman Ghani ka pata kya hai?"
3. "Kya Usman Ghani ka pehle se udhaar hai? Kitna?"

Then the confirm card lists every detail. Nothing is saved before yes.

- "nahi / nahin / koi nahi / no / skip / نہیں" skips a question. "cancel / mansookh / rehne do" ends the questions
  without saving.
- Old udhaar or a limit above Rs. 1 crore is refused as misheard, like every voice amount.
- A phone number that already belongs to another customer gets a warning on the confirm card, not a refusal.
- The same name as an existing customer is refused, and similar names are warned about, as today.
- Phones on build 6 or older don't get the questions; they keep the one-sentence behaviour. The new app says in each
  request which questions it can answer.

## Changing an existing customer (details are my call)

- A new voice command, `update_customer`, owner only (like the edit form).
- Recognised when a known customer is named with a detail and its new value, for example "Usman ka number
  03001234567 likh do", "Ali Raza ka naya number 0300...", "Usman ka pata Main Bazar Sahiwal hai", "Ali ki limit
  5000 kar do", "Ali ki udhaar ki hadd 3000", "Ali ki limit khatam kar do" (no limit), "Khalid ko zamindar likh do".
  Several details in one sentence change together.
- The confirm card shows old and new for each detail, e.g. "Ali Raza: number 0321... → 0300..., limit none →
  Rs. 5000". When nothing differs, it says so and saves nothing.
- Questions are not changes: "Ali ka number kya hai" still gives the number, and "Ali ki limit kitni hai" changes
  nothing.
- "naya customer Ali..." always means a new customer, never a change to Ali.
- A sentence that only gives an udhaar amount for a known customer goes where it goes today (sales and payments).
- A phone number already used by another customer gets the same warning.

## Not changing

The customer form, deleting customers, the old udhaar of existing customers, and what employees may do (adding and
changing customers stay owner only, by voice as on the screen).

## Release

The server part goes live when pushed to `main`. On today's app (build 6), new customers said in one sentence and
changes to existing customers work as soon as it is live. The follow-up questions need the new APK (build 7).
