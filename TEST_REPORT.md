# Smart Khata – Test Report

Date: 29 Nov 2026, rerun 7 Dec 2026 after the second to fourth voice break rounds · Branch: `feat/voice-model-and-srs-gaps` · Tested against SRS v1.2 and SDD v1.2 (test cases TC-01 to TC-23)

## Summary

| Test layer | Result |
|---|---|
| Unit and integration tests (`pytest`, backend) | **381 passed, 0 failed** |
| Code coverage of `app/services` | **91%** (CI fails the build below 70%) |
| Flutter unit and widget tests (`flutter test`) | **29 passed, 0 failed**; `flutter analyze` finds no issues (5 Dec; the app has not changed since) |
| Acceptance test against the running backend (`scripts/acceptance_test.py`) | **97 passed, 0 failed, 1 manual** |
| Walkthrough of the Flutter app in a browser (owner and employee) | All screens tested worked. Two small display issues were fixed (see below). The six phone findings and the payroll change were rechecked in the web build on 5 Dec. |
| Usability session with 5 shopkeepers (TC-23) | **Not done.** It needs real users. |

## Acceptance results by test case

| TC | Requirement | What was checked | Checks passed |
|---|---|---|---|
| TC-01 | FR-01, 5.2 | Register creates a shop and owner; the token carries the role and shop; the token expires after 24 hours | 8/8 |
| TC-02 | FR-01, 5.2 | An employee is refused all 18 owner-only endpoints (403); another shop's records come back as "not found" (404) | 4/4 |
| TC-03 | FR-02, FR-08 | A purchase adds stock, updates the buying price and the supplier balance, and posts the payment to the cash book | 2/2 |
| TC-04 | FR-02 | A stock correction below zero is rejected | 2/2 |
| FR-02 | FR-02, SDD 3.1 | A supplier payment lowers the balance and is recorded in history; a purchase with one bad line changes nothing (transaction) | 3/3 |
| TC-05 | FR-03 | Employee credit sale: stock −2, khata +300, no cash income recorded | 3/3 |
| TC-06 | FR-03 | Sending the same `client_id` twice never creates a second order | 2/2 |
| FR-03 | FR-03, UC-03 | A credit sale with no customer is rejected; an employee is refused a sale beyond the credit limit | 5/5 |
| FR-04 | FR-04 | A khata payment lowers the balance once (the duplicate is ignored) | 4/4 |
| TC-07 | FR-03, FR-04 | A return is valued after the discount, split between khata and refund, and puts stock back; returning more than was sold is rejected | 3/3 |
| TC-08 | FR-04 | A payment above the balance is kept as an advance | 1/1 |
| TC-09 | FR-05 | A voice payment returns a confirmation and a token; nothing is saved until confirmed | 5/5 |
| TC-10 | FR-05 | An employee's voice report request is refused | 5/5 |
| FR-05 | FR-05, Table 4.16 | Two confirmed voice sales create two orders; "generate bill" returns the latest order | 2/2 |
| TC-11 | FR-14 | Intent model gets 10 out of 10 new sentences right | 3/3 |
| TC-12 | FR-06 | An employee can mark only themselves, only today, only "present" | 4/4 |
| TC-13 | FR-07, FR-06 | Salary 30,000 with 2 absent days and 1 half day comes to 27,500; a finalised month is locked | 7/7 |
| TC-14 | FR-08 | An expense above the wallet balance is refused (409); an amount of 0 or less is rejected | 6/6 |
| TC-15 | FR-09 | A PDF invoice is generated | 3/3 |
| TC-16 | FR-10 | Revenue is net of returns; expenses leave out purchases, supplier payments and transfers | 4/4 |
| TC-17 | FR-11 | A product under 7 days old uses only the threshold rule | 3/3 |
| TC-18 | FR-12, 5.2, 5.3 | The backup holds all shop data and no passwords or tokens; export then import restores 100% of records | 5/5 |
| TC-19 | FR-13, 5.3 | 100 sync runs with 28 dropped responses lose nothing and add no duplicates; a rejected record is reported with a reason; employees don't see customer balances | 4/4 |
| TC-20 | FR-15 | Owner creates an employee with a login; the employee logs in; the owner edits the employee | 4/4 |
| TC-21 | FR-16 | The APK checksum is published and matches the download | 1/1 |
| TC-22 | 5.1 | A catalogue of 1,000 products is created | 4/4 |
| TC-23 | 5.5 | Usability session with 5 shopkeepers | manual |

## Performance (SRS section 5.1)

| Measure | Target | Measured |
|---|---|---|
| API response time, 95th percentile (20 users at once, 1,000 products) | ≤ 500 ms | **287 ms** (360 ms on 5 Dec, 178 ms on 29 Nov) |
| Sync 500 queued records | ≤ 60 s | **24.6 s** (30.7 s on 5 Dec, 11.4 s on 29 Nov) |
| Voice command classification and reply, server side, 90th percentile | within the 5 s total | **162 ms** (127 ms on 5 Dec, 48 ms on 29 Nov) |
| Intent model accuracy (5-split cross-validation on held-out templates) | – | **89.4% ± 1.9%** |

The 5 Dec run was made on battery power (Windows Balanced plan), which slows the processor. All three targets are met in every run.

Speech-to-text runs on the phone and was not timed here.

## App walkthrough in the browser

Owner (`admin`):
- **Login and dashboard:** login, dashboard figures.
- **Sales:** POS cash sale with stock going down; return taken off khata, with dashboard revenue dropping by the returned amount.
- **Inventory:** list and filters.
- **Suppliers:** add a supplier, record a delivery (balance owed goes up), pay the supplier (balance goes down), view history.
- **Cash book:** wallet balances and entries.

Employee (`staff`):
- **Allowed:** login; products, customers and orders.
- **Refused:** reports, cash book, employees, suppliers and backup (403).
- **Attendance:** can mark themselves present; marking another employee is refused.

Voice screen (owner, 5 Dec 2026, typed commands against the in-memory backend):
- Opens empty, with no made-up result and no pre-filled command.
- With a payment waiting for confirmation, typing "2 kilo chawal record karo" is sent as a new command and the payment is not saved (no confirm call in the server log).
- "haan" confirms; the history shows the original command with a green tick.
- Confirming after the 60-second token expired shows "Not saved: Confirmation expired or invalid…" with a red badge.

Phone findings rechecked in the web build (owner, 5 Dec 2026, in-memory backend):
- **Customers:** Muhammad Ali Alvi shows "Advance PKR 750" (it was "Cleared PKR -750"); the header shows "PKR 1200 due • PKR 750 advance". Entering 1,500 for a customer who owes 1,200 shows "Only PKR 1200 is due: PKR 300 will be kept as an advance."
- **POS:** with 3 Desi Ghee in stock, the + button turns grey at 3 and a fourth tap shows "Only 3 piece of Desi Ghee (500g) in stock".
- **Inventory:** with the low-stock filter on, "All" and the product count still cover every product.
- **Payroll:** November finalized, then voice "Bilal ki tankhwah jazzcash se de do" paid Bilal Helper's Rs. 24,000. The screen showed him "PAID · JAZZCASH", Ali with a PAY button, "Rs. 24,000 paid • Rs. 25,000 to pay" and no REOPEN. Paying Ali from CASH closed the month ("Paid from CASH, JAZZCASH"), and the cash book had one salary expense for each.

## Bugs found during testing and fixed

1. **Spoken amounts:** "paanch sau" was read as 100. The number parser was rewritten and now handles sau, hazar and lakh, plus saarhe, sawa, pone and dhai. A payment command with no amount now asks for one instead of guessing.
2. **Returns on older products:** returns failed with "Insufficient stock" for products with old-style ids (e.g. `prod-004`). The stock update now uses the stored id. A regression test was added.
3. **Rejected sales treated as offline:** the POS queued a sale the server had rejected and still showed a receipt. It now queues only when there is no connection.
4. **Orders list:** it showed oldest first with long ids. It now shows newest first, labelled "Invoice #N".
5. **Staff login:** the seeded staff account showed "No login" on the Employees screen. Logins are now also found by employee id.
6. **Dashboard cash card:** it said "In register" but shows cash sales for the period. It is now labelled "Cash sales". The real wallet balances are in the Cash Book.
7. **Inventory filter chips:** while a filter was on, the "All (N)" count showed only the filtered number. The chips now count from the full list. (The phones showed this was only partly fixed; see item 11.)
8. **Voice details (found by sending one sentence per voice command):**
   - New customer and product names kept the command words ("Bilal Ahmed add karo").
   - "10 barha do" added 2 to stock instead of 10.
   - A new product got 20 units of stock it never had.
   - A customer with no spoken phone number got a made-up one.
   - Salary could be offered as Rs. 0.
   - A supplier payment went to an invented supplier and skipped the supplier's balance.

   Now: names are cleaned. Payments match an existing supplier, can't be more than is owed, and lower the supplier balance. A missing amount or name is asked for, and the app joins your answer to the original command.
9. **Change password:** users couldn't change their own password. It is now in the menu for owner and employee. The menu also scrolls now, so the owner's last items are never cut off.
10. **Voice system, tested on purpose to break it (4–5 Dec 2026).** About 150 spoken and typed commands went through the voice engine and the confirm step. Each wrong result now has a regression test: `tests/test_voice_break_findings.py` (60 tests) and `smart_khata_app/test/voice_reply_test.dart` (8 tests).
    - **Amounts:**
      - "2 hazar 5 sau" was not read as 2,500. Lakh grouping ("1,50,000"), crore, English numbers, 21–99 in words ("pachattar") and saarhe, sawa and pone are now read as one number.
      - The biggest number was taken as the amount, so in "Ali ne 500 diye ab 1500 baqi hain" the leftover 1,500 was recorded. A number said with a money word now wins. Balances, quantities, times ("3 din pehle"), discounts and phone numbers are never the amount.
      - Amounts over Rs. 1 crore are refused by voice.
    - **Customers:**
      - Names matched inside other words ("Khalid" matched "Ali"), and the last digits of a phone number could pick a customer. Matching is now on whole words or a full phone number.
      - When two customers fit ("Muhammad"), the app asks which one. An unknown name is reported, not guessed.
      - A sale to a name that is not a customer ("Tariq ko …") quietly became a walk-in sale. A credit sale now asks for the customer; a cash sale says it will be recorded as walk-in.
    - **Meaning and direction:** these were all recorded as money received, and are now refused or explained with nothing saved:
      - money the shop paid ("Ali ko 500 diye");
      - "nahi" ("Ali ne 500 nahi diye");
      - questions ("kya Ali ne 500 diye?");
      - promises ("Ali kal 500 dega");
      - returns and udhaar.
    - **Quantities and units:**
      - Grams, ml, paao, dozen, bori and fractions are converted to the product's unit ("250 gram cheeni" = 0.25 kg). A unit that does not fit (a packet of a kg product) is refused.
      - "400 ki cheeni" sells exactly Rs. 400 worth, and a price said after the quantity ("cheeni ki bori 6500 ki") is used as the agreed price.
      - "aur" and "saath" split several items.
    - **Sales that could not be saved:** credit sales without a customer, discounts bigger than the bill and sales beyond stock were offered for confirmation and then failed. They are now refused before the confirm step.
    - **Confirm step:**
      - The server read the command again at confirm time, so what was saved could differ from what was shown (for example, a second "Ali" added in between). The confirm token now carries the exact plan shown. If the data changed, nothing is saved and the user is told (409).
      - A failed save returned 200. It now returns an error, and the token stays usable.
    - **Money out and staff:**
      - Voice expenses ignored the wallet balance that the manual screen enforces.
      - Voice salary used a different category from payroll, and could be paid in a finalised month or to an employee who has left.
      - Attendance could not record leave or a half day.
      - All of these now match the manual screens.
    - **Other:**
      - WhatsApp reminders named a fixed demo shop and were offered even when nothing was owed.
      - "Add product" invented a price.
      - The change calculator mixed up the note and the bill.
      - A follow-up could fill in demo values.
      - Commands and audio uploads had no size limit.
    - **Voice screen in the app:**
      - It opened with a made-up stock result and a pre-filled command.
      - While a confirmation was waiting, a new command containing "kar do", "record karo" or "haan" confirmed the old action.
      - A short new command ("2 kilo chawal becho") was taken as the answer to "how much?".
      - Refusals and failed saves got a green tick, and error details showed as "HttpNot saved…".
      - Now only a short reply made of yes words confirms, and an answer must look like an amount or a name. The server marks every result `ok`, and errors show the server's reason.
    - **Known limit then:** the intent model was not retrained, and it missed phrasings such as "100 ka sabun do", "50 kilo cheeni aayi" and "Surf ka stock batao". All three are handled since 6 Dec (item 12).
11. **Found on the phones (six screenshots, 5 Dec 2026), plus salary paid twice.** Each has a regression test: `tests/test_voice_break_findings.py` (now 82 tests) and, in `smart_khata_app/test/`, `khata_balance_test.dart`, `stock_rules_test.dart` and `payroll_view_test.dart`.
    - **Advance shown as a negative balance:** the Customers list said "Cleared PKR -750". It now says "Advance PKR 750". The header shows the total due and the total advance separately. Voice says "has an advance of Rs. 750" instead of a negative amount.
    - **Overpayment kept as an advance without a word:** 17,000 paid against 16,250 due quietly left Rs. 750 as an advance. The payment dialog and the voice confirmation now say how much is due and how much will be kept as an advance.
    - **"علوی کا خاطہ بتاؤ" gave the shop total:** the misspelt "خاطہ" was not taken as khata, and "علوی" did not match the customer saved as "Alvi". These spellings are now known. Names also match across Urdu and Roman spellings by sound (علوی and Alvi, محمد and Muhammad), while different names such as محمد and Mahmood stay apart.
    - **Money given to a customer read as a sale:** "محمد علی کو ساڑھے سات سو … کیش سے دو" was taken as a sale and asked which product. Money the shop gives someone is now explained and never saved, and the customer's advance is named if there is one. "cash se" and "JazzCash se" now only name the wallet, so "Ali ko 750 cash se diye" is not read as money from Ali.
    - **Inventory counts with a filter on:** the phone still showed "All (1)" and "1 Products" with the low-stock filter on, because the screen asked the server for the low-stock items only. It now loads the full list and filters on the phone, so every count comes from the full list.
    - **POS sold more than the stock:** 38 Desi Ghee could be added with 25 in stock. The + button now stops at the stock with a message, out-of-stock items are marked, and the cart is checked again before the sale is sent.
    - **Salary paid twice:** "Bilal ko 15000 tankhwah di" in the middle of the month posted a salary that payroll did not know about, so the Payroll screen then paid the full month again. Decided from the documents: SRS Table 4.16 (`pay_salary` takes employee, month and wallet), UC-07 (the owner marks each salary of a finalized month paid from a chosen wallet), FR-07 and the SDD (only a finalized record is marked paid, and it posts a cash book expense). Salary is now paid only from a finalized payroll month:
      - Voice "Bilal ki tankhwah cash se de do" pays Bilal's line in the latest finalized month (or the month said, such as "June ki" or "pichle mahine ki") at the payroll amount. It posts one salary expense and marks the line paid in Payroll.
      - Voice explains and saves nothing when the month is not finalized, when the amount differs from payroll (part or advance salary), or when the salary is already paid. "15000 ka kharcha salary mein likho" is taken as salary, not a misc expense.
      - The Payroll screen pays one salary at a time (`POST /api/payroll/{id}/lines/{employee_id}/pay`) or all that are left. A salary already paid, by voice or on the screen, is never paid again. A month with a paid salary cannot be reopened.
      - Each salary shows its wallet ("PAID · JAZZCASH"), and the month shows what is paid and what is still to pay.
    - **Known limit, not fixed:** giving a customer's advance back (a refund) is not recorded in the app. Voice names the advance and says so.
12. **Voice system, second to fourth break rounds (6–7 Dec 2026).** Three more probe sets (210 typed commands in Urdu script, Roman Urdu, English and Punjabi) and many single checks went through the voice engine on a seeded shop; commands that save something also went through the confirm step. Each wrong result has a regression test in `tests/test_voice_round2.py` (188 tests). The probe sets used for all four rounds (474 commands) now give the expected result for every command.
    - **Sales:**
      - A sale not paid for ("paise baad mein", "Ali ke naam likh do") was saved as cash, and a part-paid sale put the whole bill on the khata. Only the unpaid part goes on the khata now. A part-paid sale with no customer asks whose khata.
      - "100 rupay chhod do" and "20 kam" were read as the price. They are discounts now. The rounding that makes a Rs.-worth line cost exactly what was said is no longer shown as a discount.
      - "50 wala sabun" (the 50-rupee soap) was read as 50 soaps. "pauna kilo" (¾ kg) was read as 1 kg. "100 ka sabun do", with soap at Rs. 120, now says Rs. 100 does not buy a whole piece.
      - "daal do" (put it) next to a product was taken for daal, the lentil.
      - Goods put on the khata with only their worth ("Ali ko 500 ka saman udhaar diya") now ask which items.
      - None of these are sales any more: "Ali ko 2 kilo cheeni chahiye" (Ali needs it), "mujhe chai pila do", and "Ali aaya aur 2 kilo cheeni le gaya". That last one had been offered as stock coming in; it is a sale now.
    - **Payments:**
      - Two payments said in one command were merged. In "Ali ne 500 diye, ab 700 baqi hain", the balance left was read as a second payment.
      - Paying back udhaar was refused as credit or a return. "Ali ne poora hisaab chuka diya" now pays the whole balance, and "Ali ka 500 aa gaya" is a payment. "Ali ka 200 maaf kar do" (writing it off) is explained and not saved.
      - A payment said for an earlier day ("Ali ne kal 500 diye", "parson", "3 din pehle", "5 tarikh ko") was saved with today's date. It is now saved on that day, and the confirm message shows the date. Some day words say when the rest will come or what the money is for, such as "baqi kal dega" and "kal wala udhaar". With those, the payment stays on today.
    - **Stock:**
      - Stock was added when it was to be lowered or only looked at ("چینی کا اسٹاک بتاؤ", "Surf ka stock batao"). Adding now needs a word for adding and a quantity.
      - "2 anday toot gaye" (2 eggs broke) was offered as a cash sale. Broken, spoiled and stolen goods now point to Adjust Stock on the Inventory screen.
      - Goods from a supplier ("Hamza se 50 kilo cheeni aayi", or goods said with their cost) now point to the Delivery button on the Suppliers screen. That way the stock and the supplier's bill are recorded once.
      - "cheeni 2 kilo kam hai" (running short) now shows the stock instead of making a sale.
    - **People:**
      - Two people in one command ("Bilal aur Ali Helper aaye", "Ali aur Ali Raza ne 500 diye") were taken as one person. Voice now asks for one at a time.
      - A product word in a name ("Ali Chawal Wala") made "Ali ko 2 kilo chawal udhaar do" pick the wrong customer.
      - "Hamza Traders paid 5000" (they paid the shop) was offered as a payment to them. A customer's payment was offered as a supplier payment. "Hamza Traders ka balance" answered "No customer called 'Traders'".
      - "Ali ka number kya hai" and a supplier's number are answered now. A new number said for a customer is not dialled as the old one, because voice does not change numbers.
      - A known customer's name was offered as a new customer, and an employee who has left ("Imam Din aaya") was offered as stock.
    - **Attendance and salary:** another day's attendance was marked as today, sometimes from a question. Voice now marks only today. A salary advance is not given by voice, and a question about a salary is answered from payroll.
    - **Expenses:**
      - "chai pani 300" was filed as utilities (water). It is operations now.
      - An expense said for an earlier day is saved on that day.
      - A sale, a stock addition or a supplier payment said for an earlier day goes in with today's date, and the confirm message now says so.
    - **Reports:**
      - A report for another period got today's figures. This covered "kal", "is hafte", "pichle mahine", "June", "is saal", "2 din pehle", "parson", "pichle 7 din" and "5 tarikh".
      - "aaj ka kharcha kitna hai" is answered now.
    - **Pakistan time:** the dashboard and reports used the UTC date, so between midnight and 5 am a sale counted on the day before. A day now starts at midnight Pakistan time. The app's Reports screen uses the same summary, so it is fixed too. Checked live at 00:03 on 7 Dec (19:03 UTC on 6 Dec): the sale counted on 7 Dec in the summary, on the dashboard and by voice, and "kal ki sale" left it out. The whole suite and all probe sets also pass at that hour.
    - **Confirm step:** when two taps on Confirm reached the server together, the second got a server error (500) on MongoDB. It now gets 409, and the entry is saved once. The in-memory test database now refuses a duplicate id, as MongoDB does.
    - **Model:**
      - 37 training sentences were tried for phrasings the model was unsure of.
      - Held-out accuracy was lower on all 5 paired seeds, by 5 points on average, and 4 commands that had passed then failed.
      - They were not kept. The rules above handle these phrasings, and the model is unchanged (89.4% ± 1.9% cross-validated).

## Not covered

- TC-23: usability with 5 real shopkeepers.
- On-device testing on an Android phone: speech-to-text, printer and installing the APK update. The browser build can't do these.
- The app changes of 4–5 Dec 2026 (voice, Customers, Inventory, POS and Payroll screens) are in APK build 6 but have not been tried on a phone yet.
- MongoDB Atlas: the password in `.env` is now rejected ("bad auth"), so these runs used the in-memory store. (`backend-memory` in `.claude/launch.json` now points at a closed port, so it falls back to the in-memory store even when a local MongoDB is running.) Transactions were tested on Atlas earlier in the project. Put the new password in `smart_khata_backend/.env` to run on Atlas again.

## How to rerun

```
cd smart_khata_backend
py -3.13 -m pytest --cov=app/services
py -3.13 scripts/acceptance_test.py --base http://127.0.0.1:8000
```
