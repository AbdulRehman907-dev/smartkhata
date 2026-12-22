# Smart Khata – Test Report

Date: 29 Nov 2026, rerun 8 Dec 2026 after the second to fifth voice break rounds, the Reports and Add Stock fixes, customer details by voice and the accuracy work · Branch: `feat/voice-model-and-srs-gaps` · Tested against SRS v1.2 and SDD v1.2 (test cases TC-01 to TC-23)

## Summary

| Test layer | Result |
|---|---|
| Unit and integration tests (`pytest`, backend) | **597 passed, 0 failed** |
| Code coverage of `app/services` | **91%** at the last coverage run (CI fails the build below 70%) |
| Flutter unit and widget tests (`flutter test`) | **79 passed, 0 failed**; `flutter analyze` finds no issues (15 Dec) |
| Voice system (model + rules) on 152 new hand-written commands (`ml/intent_dataset/system_eval.py`) | **95.4%** right (was 92.8%) |
| Acceptance test against the running backend (`scripts/acceptance_test.py`) | **97 passed, 0 failed, 1 manual** |
| Walkthrough of the Flutter app in a browser (owner and employee) | All screens tested worked. Two small display issues were fixed (see below). The six phone findings and the payroll change were rechecked in the web build on 5 Dec. The 7–8 Dec changes (Reports tabs, one add button, POS search, the new Add Stock dialog) were checked in the web build at phone size on 8 Dec. |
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
| API response time, 95th percentile (20 users at once, 1,000 products) | ≤ 500 ms | **387 ms** (147 ms on 7 Dec, 287 ms on 6 Dec, 360 ms on 5 Dec, 178 ms on 29 Nov) |
| Sync 500 queued records | ≤ 60 s | **25.8 s** (11.2 s on 7 Dec, 24.6 s on 6 Dec, 30.7 s on 5 Dec, 11.4 s on 29 Nov) |
| Voice command classification and reply, server side, 90th percentile | within the 5 s total | **78 ms** (75 ms on 7 Dec, 162 ms on 6 Dec, 127 ms on 5 Dec, 48 ms on 29 Nov) |
| Intent model accuracy (5-split cross-validation on held-out templates) | – | **90.0% ± 2.5%** (89.4% ± 1.9% before 8 Dec) |
| Whole voice system on new hand-written commands (`final_eval.jsonl`, scored once) | – | **95.4%** (145 of 152) |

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
13. **Voice system, fifth break round (7 Dec 2026, from the phone).** On the phone, "tell me alis remaining balance" was answered with every customer's total (Rs. 0 owed, Rs. 750 held as advances), not with Ali's balance. English phrasings like it were then tried on the seeded shop. Each "before" below was checked against the engine as committed before this round. Each wrong result has a regression test in `tests/test_voice_round2.py` (41 more, 229 in all). The probe sets of all rounds (474 commands) still give the expected result for every command, and the acceptance suite still passes (97 of 97).
    - **A name said with an English 's':**
      - "alis balance" (Ali's, typed without the apostrophe) did not find Ali, and the reply was every customer's total. "what is noors balance" and "show alis khata" got "say that again". "Ali Razas balance" gave Ali's balance, not Ali Raza's, and "what does ali owe" was taken as a price check. A name that ends in s (a Haris next to a Hari) stays that name.
      - "what is alis number" and "give me alis phone number" did not find Ali either, and "alis payment of 500 received" answered "No customer called 'Customer'".
      - "what is sajid's balance" and "balance of sajid", with no customer called Sajid, were answered with every customer's total. They now say there is no customer called Sajid, also when the phone keyboard types a curly apostrophe (’).
    - **Totals:**
      - "total balance of all customers", "how much do all customers owe" and "sab customers ka total balance" were offered as new customers with those names. "what is the total udhaar" got "say that again", and "market mein kitna udhaar hai" the help list. They all give the total now.
      - The total now says in English that it is all customers together, and names the three who owe the most. "who owes me money" (which got the help list) and "kis ka udhaar sab se zyada hai" (which got "say that again") give this answer too.
      - "how much do i owe" was answered with what the customers owe the shop. It now gives what the shop owes its suppliers and which supplier is owed the most. "mujhe kitna dena hai" (which got the help list) and "sab suppliers ka balance" (which got "say that again") give the same.
    - **Payments:**
      - "noor paid 200 today" and "ali raza paid 300 today" were offered as shop expenses, and "bilal paid 200 today" marked the employee Bilal Cashier present. All three are offered as the customer's payment now.
      - "paid ali 500", "paid 500 to ali" and "gave 500 to ali raza" (the shop paid the customer) were offered as the customer paying the shop. Voice now says this is not money received and saves nothing. "500 paid by ali" is still Ali paying the shop.
    - **Questions:** an English question was not always taken as one. "did ali pay 500" was offered as a payment of Rs. 500. "how much salary is remaining for bilal", "what is bilal's salary" and "has bilal's salary been paid" were offered as paying Bilal's salary of Rs. 25000. A command that starts with a question word (what, how, who, did, does, has and others) is now taken as a question, so it is not offered as a payment, sale, expense, stock addition, salary or attendance. A salary question is answered from payroll. A Roman Urdu sale that starts with "do" (two, or give) is still a sale.
    - **Known limit, not fixed:** a name the shop does not have, typed with an 's' and no apostrophe ("what is sajids balance"), still gets the total, because "sajids" could be any word. The reply now says it is all customers together.
    - **Model:** not changed. The rules handle these phrasings.
14. **Reports, inventory and Add Stock (7–8 Dec 2026, from four phone screenshots).**
    - **Reports showed Rs. 0 in every tab.** The Cash Book tab showed Rs. 0 and no entries, while Cash Book & Expenses (from the menu) showed the shop's payments. The Reports screen loaded its three tabs together and blanked all three when the summary or the forecast failed. Each tab now loads on its own. A tab that fails says "Could not load the …" with TRY AGAIN, and never shows Rs. 0 as if it were the balance (`test/reports_screen_test.dart`, 3 tests).
    - **Why the summary failed on the server:** not confirmed on the live data (it needs the Render log). A record with an empty (null) field, such as a sale line saved without a buying price, made the summary, the dashboard, the cash book or the forecast fail with a server error. An empty amount now counts as 0 and an empty list as no lines (`tests/test_report_old_records.py`, 16 tests).
    - **Two add buttons** on Customers & Khata and on Inventory (one in the top bar, one round one at the bottom): the top-bar ones are gone. **The QR icon** in the POS search box did nothing and is gone (`test/screen_layout_test.dart`, 3 tests).
    - **Add Stock takes the buying price, the selling price and the wallet that paid.**
      - The buying price becomes the average of the stock on hand and the new stock, weighted by quantity: 10 kg at Rs. 80 plus 50 kg at Rs. 100 gives Rs. 96.67. A typed selling price applies to all the stock.
      - The money paid is saved in the Cash Book as a stock purchase (category `purchases`), which is not counted again in profit.
      - The dialog shows the new average and the profit per unit before saving. The wallet list sits right under the quantity, because a Cash Book entry cannot be deleted.
      - Supplier deliveries keep the newest buying price, as SDD 6.2 says: on 8 Dec the owner decided not to average them. TC-03 and `tests/test_transactions.py` expect 100, as before.
      - 12 backend tests (`tests/test_add_stock_average.py`) and 10 app tests (`test/add_stock_dialog_test.dart`).
    - **Small phones:** a product's options sheet needed about 780 px of screen height and was cut off below that; it scrolls now. The Inventory summary banner was wider than a 360 px phone with the test font; its figures shrink to fit.
    - **Acceptance TC-16** asked the summary for the UTC date, while reports count Pakistan days. It failed for any run between 00:00 and 05:00 Pakistan time (95 of 97 at 00:00 on 8 Dec). It now asks for the Pakistan days the run covers, and the rerun at 00:02 passed 97 of 97.
    - **Known limits, not changed:**
      - The Add Stock preview rounds a half paisa up, while the server rounds it to even, so the preview can be Rs. 0.01 off in rare cases.
      - Two phones adding stock to one product at the same moment can work out the average from stale stock.
      - The Reports cash book list showed each entry's UTC date (fixed on 8 Dec: see item 15).
15. **Four findings from a review of the 7–8 Dec work (8 Dec 2026).**
    - **NaN or Infinity as a price:** a client other than the app could send `NaN` or `Infinity` as a buying price, quantity or amount, and the server saved it, so the average price and the reports went wrong. Every request model now refuses numbers that are not finite, with a 422 that names the field (`tests/test_finite_numbers.py`, 25 tests).
    - **Add Stock text boxes not freed:** the dialog made new text controllers each time it opened and never released them. It is now its own widget that frees them when it closes, by Cancel or by Save.
    - **Option buttons cut off on a 375 px phone** ("Add St", "Deduct /"): the choices wrap and their labels shrink to fit.
    - **Reports cash book dates:** each entry now shows its Pakistan date (UTC + 5), so an entry made at 1:30 am no longer shows the day before.
    - App tests: `test/add_stock_dialog_test.dart` (3 more), `test/pk_time_test.dart`, `test/reports_screen_test.dart` (1 more).
    - **Tap ripple hidden on Inventory and Customers rows** (found by CI on 8 Dec, whose newer Flutter checks for it): each row sat in a white box that covered its ripple. The rows now have their own Material (`test/list_tile_ink_test.dart`, 2 tests).
16. **New customers by voice, with their details (8 Dec 2026).**
    - "naya customer Usman Ghani" asks, one question at a time, for the phone, the address and any old udhaar (Urdu, English in brackets); "nahi" skips a question, and details already said are not asked again. Then the confirm card shows everything, and Confirm saves the customer once. While a question is open, "stop" or "cancel" ends it.
    - Only an app that says it can answer (build 7 sends `can_answer`) gets the questions; older apps get the confirm card at once, as before.
    - A known customer's phone, address, credit limit or type can be changed by voice ("Ali ka naya number 03009998887"). The card shows the old and the new value; nothing is saved without Confirm, a phone that another customer already has is warned about, and two customers with the same name are asked about.
    - Tests: `tests/test_voice_customer_details.py` (36), `smart_khata_app/test/voice_reply_test.dart` (13) and `test/voice_customer_questions_test.dart` (5 screen tests).
17. **Voice accuracy above 95% (8 Dec 2026).**
    - **How it was measured:** two sets of 152 commands each (8 per intent in Urdu script, Roman Urdu, Punjabi, English and mixed), written by hand and never used for training. Each went through the whole system (model + rules) in a seeded shop. The first set guided the changes. The second was written before any change and scored once, at the end.
    - **Result:** on the second set the system went from 92.8% to **95.4%** (145 of 152; 2 asked to repeat, 5 wrong guesses that save nothing without Confirm). The first set went from 90.1% to 97.4%. The model alone, cross-validated on unseen sentence patterns: 89.4% ± 1.9% → 90.0% ± 2.5%.
    - **What changed:** the normaliser glosses Punjabi, regional and English words ("kinni", "vikri", "bhaao", "wages", "ring") and spoken numbers to the words the model knows (`tests/test_intent_synonyms.py`, 13 tests). The app's model is now trained on every sentence pattern; its reported scores still come from a model that never saw the test patterns.
    - **Three commands the new model changed**, now handled by the rules: "paani ka bill 900" was read as a bill to print (it is an expense), "2 kilo cheeni wapas aayi" was offered as +2 kg of stock (returns are recorded from the order screen) and "2 ande do, purane toot gaye the" was refused as broken goods (it is a sale). Tests in `tests/test_voice_round2.py` (2 more, 231 in all). All 474 probe commands of the earlier rounds give the expected result.
    - **Limit:** the sets were written by the developer, so they test new phrasings, not new speakers or speech-recognition errors.
18. **Build 7 on the phone (9 Dec 2026).** Three problems seen in the screenshots, fixed:
    - **Cash card PKR 0 on "All Time".** Revenue, Orders and Profit followed the chosen period, but Cash was always today's server figure. Now Today shows what was received today (sales plus khata payments) and the other periods show what was paid at the sale in that period (cash and wallet sales, the paid part of partial sales). `smart_khata_app/test/period_cash_test.dart` (3).
    - **"نیا کسٹمر ایڈ کرو" asked the phone of a customer named "ایڈ".** The command's own words (ایڈ، بناؤ، شامل، کھولو) are never the new customer's name; it now asks for the name first.
    - **A phone answer heard as "300ز" was lost.** The app sent it as a new command, which went unknown. Now a short reply that starts like a number answers the phone question; if it is not a whole number, the server asks again for all 11 digits and keeps the question open, and a stray letter is not added to the name.
    - **Second phone check (13 Dec):**
      - **The Cash card's wallet sheet stopped half way up**, and its View Cashbook button was cut off and did not respond. The sheet was taller than the half screen Flutter allows by default. It now opens fully, scrolls if needed and keeps the button above the gesture bar (`test/wallet_sheet_test.dart`).
      - **"zero three double zero ..." could not be given as the phone number.** Digits said as words are now read as the number, in English (also heard in Urdu script), Urdu and Punjabi, with "double" and "triple". Only a run of three or more number words with a zero, a double or "number" before it counts, so "do kilo cheeni do" is unchanged.
      - **English and Punjabi** now get the same questions as Urdu: "add new customer Usman Ghani", "open a new account for Usman Ghani", "navaan gahak Usman Ghani", "نواں گاہک عثمان غنی", and "nai", "naheen", "نئیں" skip a question. Whole conversations in each language were run through the server; they found two more name errors, now fixed: "ایڈ نیو کسٹمر عثمان غنی" (English "new" heard in Urdu script) and "Usman Ghani da navaan khaata khol do" (Punjabi "da", of) no longer put those words in the name.
    - Tests: `tests/test_voice_customer_details.py` (47 more) and `test/voice_reply_test.dart` (2 more). The probe rounds (474 commands) and the accuracy sets (97.4% and 95.4%) are unchanged. Not fixed: "نیا دکاندار ایڈ کرو" still goes unknown, because دکاندار can mean the shop's own supplier or a customer who is a shopkeeper.
19. **Dashboard period cards with a busy store (13 Dec 2026).** After five demo stores with 60 days of orders were added (`scripts/seed_stores.py`), This Week, This Month and All Time showed only the latest 100 orders, which the order list returns: Madina General Store (about 100 orders a week) showed one week as All Time. The cards now show the server's report for the period, which counts every order; the report also gives the order count and what was paid at the sale. Offline, or for staff, the cards still add up the orders on the phone. Tests: `tests/test_period_totals.py` (150 orders), `tests/test_seed_stores.py`, `smart_khata_app/test/dashboard_period_test.dart` (fails without the fix) and `test/period_cash_test.dart` (4 more).
20. **Phone number with zero heard as ز (15 Dec 2026).** On the phone, "zero three double zero six nine four five nine zero seven" came out as "ز3006945907": the Urdu recogniser writes the first spoken zero as the letter ز (on screen it shows after the digits, because ز is right-to-left). The mic also sent after a 1.6-second pause in the middle of the number, so only "ز300" went, and because it did not start with a digit it was sent as a new command and came back unknown. Now: ز before digits counts as 0 and a number said without its first zero ("300 6945907") gets it back, on the server; the app treats an answer starting with ز as the phone answer (and ignores direction marks); and while a phone number is being said the mic waits 4 seconds of silence before sending (3 seconds for the address and old udhaar), up to 20 seconds in all. If a number is still cut, the question stays open and the full number can be said again. Tests: `tests/test_voice_customer_details.py` (6 more), `test/voice_reply_test.dart` (2 more) and `test/voice_customer_questions_test.dart` (1 more; on the old code it sends "ز300" alone, as the phone did).
21. **House numbers in an address (15 Dec 2026).** "ek sau ikasi bata 2 x block lahore" (house 181/2, X Block) as the answer to "what is the address?" was sent as a new command and came back unknown, because "bata" is also a command word ("tell"). Addresses said in Urdu script or English were saved, but word for word ("ایک سو اکیاسی بٹا دو ..."). Now the app keeps "bata" between two numbers as part of the address, and the server saves a spoken house number as digits: "ek sau ikasi bata do", "ایک سو اکیاسی بٹا دو" and "181 by 2" all become 181/2, and "gali number paanch" becomes "gali number 5". A number word on its own stays as said, so place names such as Teen Talwar and Do Darwaza are not changed; "Do Darwaza" had also been losing its "Do", which is fixed. Tests: `tests/test_voice_customer_details.py` (16 more) and `test/voice_reply_test.dart` (1 more).

22. **New Sale with one open cart, and walk-in customers (16–17 Dec 2026).** The POS saved one order per voice command and had no way to build one order item by item, change or remove an item, or sell to someone not in the customer list. Now the cart stays open: items are added by touch (+, or a tap for an exact quantity) or by voice on the POS screen ("2 kilo chawal daal do", "3 kilo cheeni bhi", "cheeni 2 kilo kar do", "chawal hata do", "sab hata do", in Urdu, Roman Urdu, Punjabi and English), and "bas" / "bill bana do" reads the whole cart back once before it is saved as one order (same offline queue and client_id as before). Nothing is saved and no stock moves before that. Voice uses the new `POST /api/ai/cart`, rules on top of the sale reader; the intent model is unchanged. A customer not in the list is a walk-in: the order keeps their name (typed, or "naam Ahmed hai", "Tariq ke liye", "Tariq ko 2 kilo cheeni do"), no customer record is made, and it must be paid in full; credit or part payment is refused with an offer to add the customer ("naya customer Tariq" opens the Add Customer form filled in). Tests: `tests/test_pos_cart.py` (72) and `smart_khata_app/test/pos_cart_test.dart` (16). Checked in the web build against the in-memory backend (touch: add, change, remove, walk-in refused credit, walk-in cash sale saved once; voice phrases sent to the server). The microphone itself needs a phone.

23. **POS review (22 Dec 2026).** Problems found in the New Sale screen and fixed:
    - **Two phones could lose a sale.** The sale's client_id was only the time in milliseconds; two phones saving in the same millisecond gave the same id, and the server kept the first and took the second for a repeat. It now ends in 10 random letters.
    - **An offline sale did not lower the stock on the phone,** so the next offline sale could sell stock that was already gone. The queued sale now lowers the saved stock and raises the customer's saved khata at once; the server's figures replace them at the next sync (SRS Table 4.17).
    - **No discount.** Checkout has a discount field, and voice takes "50 rupay discount", "discount 50", "10 percent discount", "100 ki riayat" and "discount hata do". The cart total, the read-back and the order all count it.
    - **Payment said without "bas" was not understood.** "cash", "jazzcash se", "udhaar", "200 abhi baqi udhaar", "300 diye baqi khate mein" and "Ali ke khate mein" now set the payment; "bas 200 abhi baqi udhaar" was read as all on credit and is now Rs. 200 paid, the rest on the khata. Credit for a walk-in is refused as before.
    - **A command that failed half-way still changed the cart** ("chawal ki jagah 2 kilo cheeni" set the rice to 2 kg, then asked how much sugar). A refused command now leaves the cart exactly as it was. "chawal ki jagah anday" / "2 litre oil instead of rice" now swap the item.
    - **Credit limit was only checked when saving.** The read-back and the checkout sheet now warn the owner when a bill takes the khata past the limit, and stop an employee before saving (only the owner can go past it, as the server already required).
    - **Employees saw "Due Rs. 0"** for every customer in the picker (the server hides balances from them); the picker now shows only the phone number to an employee.
    - **One tap per spoken command.** The mic now stays on hands-free after one tap: it listens again after each spoken reply until "bas", then listens for "haan" at checkout, where anything else ("jazzcash se", "cheeni hata do") is taken as a cart command. It stops on a tap, after silence, or when the sale is saved. A new customer's form still needs a tap on Add.
    - The sale could be saved twice if "haan" and the button came together; the second is now ignored.

    Tests: `tests/test_pos_cart.py` (96, 24 new), `smart_khata_app/test/pos_cart_test.dart` (20, 4 new). Checked in the web build against the in-memory backend: Rs. 100 discount typed at checkout, total and cart panel Rs. 1200, owner warned that Kamran's khata goes to Rs. 1500 past his Rs. 1000 limit, the sale saved once with the new client_id, discount 100 and Rs. 1200 on khata, stock lowered. Hands-free listening needs a phone.

### 24. Product names and loose goods in voice (22 Dec 2026)

A product can have many names ("chawal", "chol", "kainat") and is said in Urdu, Roman Urdu or Punjabi, often misspelt
by the phone's speech recogniser. Four layers now find it:

1. **Other names per product**: typed on Add / Edit Product ("Other names for voice"), saved in `aliases`.
2. **Learnt names**: when voice asks "Did you mean ...?" the shopkeeper taps the product; the owner can tick
   "remember" and the word is saved as that product's name (`POST /api/products/{id}/aliases`, owner only;
   a name taught for another product moves there).
3. **Per-shop spelling matcher** (`app/services/product_matcher.py`): character n-gram TF-IDF over the shop's own
   product words. Close words are read as the shop's word; weaker ones ask "did you mean". Customer names and
   command words are never changed. Thresholds chosen on the dev set only.
4. **Punjabi and everyday names**: chol / chaul, khand / shakkar, loon, gheo, chaa, duddh, aanday ...

Loose goods: grams, pao / paa, chatank, seer, maund, bori, ml, half and quarter words, dozen, a tray of eggs (30);
"6 ande" for eggs stocked in dozens is six eggs; Rs. amounts and loose eggs cost exactly what was said.

Product-name test set (`ml/intent_dataset/product_match_eval.py`, 17-product shop with two rices and two daals):

| Setup | dev (60) right / right or one tap | final (97) right / right or one tap | final wrong |
|---|---|---|---|
| A word lists only (before) | 66.7% / 68.3% | 59.8% / 62.9% | 0.0% |
| B + Punjabi names | 83.3% / 85.0% | 76.3% / 79.4% | 0.0% |
| C + spelling matcher | 93.3% / 100% | 90.7% / 95.9% | 1.0% |
| D + shop's other names | 93.3% / 100% | 90.7% / 96.9% | 0.0% |

Whole voice system unchanged: final_eval 95.4%, fresh_eval 96.7%.
Tests: `tests/test_product_names.py` (44), `test/pos_cart_test.dart` (other names).

### 25. Speech recognition on the phone, and smaller APKs (22 Dec 2026)

The app can recognise speech itself: OpenAI's open Whisper model runs on the phone through whisper.cpp
(`whisper_ggml`), so no audio leaves the phone. The model (base, 148 MB) downloads once, with its progress shown.
The phone's own recogniser stays the default in build 14; a button on the voice screen switches to Whisper base or
tiny. The web build uses the browser's.

Word errors on 100 recordings of read Urdu (Google FLEURS test set, `ml/speech/whisper_compare.py`, faster-whisper
int8 on a PC):

| Whisper size | Word error rate | Character error rate |
|---|---|---|
| tiny | 66.2% | 32.0% |
| base | 51.2% | 21.9% |
| small | 35.7% | 14.3% |

These are long news-style sentences, not shop commands. **Accuracy on spoken shop commands is not measured yet**: it
needs the 30 recordings listed in `ml/speech/commands_labels_template.jsonl`.

One APK per phone type (`flutter build apk --split-per-abi`), without FFmpeg: 24.1 MB for 64-bit phones, 21.4 MB for
32-bit ones, and 44.4 MB for the one that fits both (build 13 was 60.6 MB). `/api/app/version` and `/api/app/download` take `?abi=`; a phone that does not say
its type (apps before build 14) gets the APK that fits every ARM phone.

Checked on an Android 16 emulator: build 13 is offered build 14 with its notes; after installing it over build 13 the
shop is still signed in and the voice screen uses the phone's recogniser; the update check with the phone type; the
message and retry when the Whisper model cannot be downloaded. **Not checked: a spoken command on a real phone** (the
emulator opens its microphone too slowly for the app's 2-second limit, which is the same as in build 13), and Whisper
with real speech.
Full run before release: backend 739 passed, app 110 passed, `flutter analyze` clean.
Tests: `test/speech_engine_test.dart` (9), `tests/test_employees_and_update.py` (one APK per phone type).

### 26. Several open bills, and offline records sent by themselves (23 Dec 2026)

**Open bills.** New Sale keeps up to 10 bills open, one tab each, with their own cart, customer, discount and payment.
Only the bill that is paid is sent; the others stay open, also after the app is closed. Logging out clears them.

**Automatic sending.** Until build 14 offline records were sent only by "Sync Now". While the app is open it now looks
every 20 seconds and sends them when the server can be reached; after a failed send the wait doubles from 30 seconds
to 15 minutes. Two more faults fixed on the way: queued records did not name their shop, so another shop logging in on
the same phone would have sent them as its own; and attendance added during a send was lost.

Checked with the demo shop on the in-memory server:

| Check | Result |
|---|---|
| Web: two bills, the second paid first in cash, then the first on khata after a reload | Each payment changed only its own stock, cash and khata |
| Android 16 emulator: a bill paid offline with another open, app force-closed | The sale stayed queued once; the other bill was still there |
| A sale saved offline by the version before, app updated, then network on | Sent once, 20 s after the network returned |
| Shop A's sale queued, shop B logged in for 50 s, then shop A again | Nothing sent for B; sent once 16 s after A's login |

**Not checked:** a real phone; khata payments, returns, expenses and attendance sent automatically on a device (they use
the same path as sales).
Tests: `test/open_bills_test.dart` (10), `test/pos_open_bills_screen_test.dart` (8), `test/auto_sync_test.dart` (7).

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
py -3.13 ml/intent_dataset/system_eval.py
```
