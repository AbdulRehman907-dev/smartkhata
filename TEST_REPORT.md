# Smart Khata – Test Report

Date: 29 Nov 2026 · Branch: `feat/voice-model-and-srs-gaps` · Tested against SRS v1.2 and SDD v1.2 (test cases TC-01 to TC-23)

## Summary

| Test layer | Result |
|---|---|
| Unit and integration tests (`pytest`, backend) | **74 passed, 0 failed** |
| Code coverage of `app/services` | **84%** (CI fails the build below 70%) |
| Acceptance test against the running backend (`scripts/acceptance_test.py`) | **97 passed, 0 failed, 1 manual** |
| Walkthrough of the Flutter app in a browser (owner and employee) | All screens tested worked. Two small display issues were fixed (see below). |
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
| API response time, 95th percentile (20 users at once, 1,000 products) | ≤ 500 ms | **148 ms** |
| Sync 500 queued records | ≤ 60 s | **11.1 s** |
| Voice command classification and reply, server side, 90th percentile | within the 5 s total | **54 ms** |
| Intent model accuracy (5-split cross-validation on held-out templates) | – | **87.3% ± 2.6%** |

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

## Bugs found during testing and fixed

1. **Spoken amounts:** "paanch sau" was read as 100. The number parser was rewritten and now handles sau, hazar and lakh, plus saarhe, sawa, pone and dhai. A payment command with no amount now asks for one instead of guessing.
2. **Returns on older products:** returns failed with "Insufficient stock" for products with old-style ids (e.g. `prod-004`). The stock update now uses the stored id. A regression test was added.
3. **Rejected sales treated as offline:** the POS queued a sale the server had rejected and still showed a receipt. It now queues only when there is no connection.
4. **Orders list:** it showed oldest first with long ids. It now shows newest first, labelled "Invoice #N".
5. **Staff login:** the seeded staff account showed "No login" on the Employees screen. Logins are now also found by employee id.
6. **Dashboard cash card:** it said "In register" but shows cash sales for the period. It is now labelled "Cash sales". The real wallet balances are in the Cash Book.
7. **Inventory filter chips:** while a filter was on, the "All (N)" count showed only the filtered number. The chips now count from the full list.
8. **Voice details (found by sending one sentence per voice command):**
   - New customer and product names kept the command words ("Bilal Ahmed add karo").
   - "10 barha do" added 2 to stock instead of 10.
   - A new product got 20 units of stock it never had.
   - A customer with no spoken phone number got a made-up one.
   - Salary could be offered as Rs. 0.
   - A supplier payment went to an invented supplier and skipped the supplier's balance.

   Now: names are cleaned. Payments match an existing supplier, can't be more than is owed, and lower the supplier balance. A missing amount or name is asked for, and the app joins your answer to the original command.
9. **Change password:** users couldn't change their own password. It is now in the menu for owner and employee. The menu also scrolls now, so the owner's last items are never cut off.

## Not covered

- TC-23: usability with 5 real shopkeepers.
- On-device testing on an Android phone: speech-to-text, printer and installing the APK update. The browser build can't do these.
- MongoDB Atlas: the password in `.env` is now rejected ("bad auth"), so these runs used the in-memory store. Transactions were tested on Atlas earlier in the project. Put the new password in `smart_khata_backend/.env` to run on Atlas again.

## How to rerun

```
cd smart_khata_backend
py -3.13 -m pytest --cov=app/services
py -3.13 scripts/acceptance_test.py --base http://127.0.0.1:8000
```
