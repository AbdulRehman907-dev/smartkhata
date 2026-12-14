# Smart Khata: project status and handoff

Last updated: 8 Dec 2026 · Branch: `feat/voice-model-and-srs-gaps`, kept equal to `main` when pushed (`main` is what Render deploys). Everything up to 8 Dec is pushed, live on Render and released as APK build 7 (8 Dec): the 7–8 Dec Reports, inventory and Add Stock work and the 8 Dec voice work (customer details, accuracy). CI passes on `main`.

## What the project is
- **Backend:** FastAPI on Python 3.13 (`py -3.13`), using MongoDB Atlas through Motor. Each shop's data is kept separate, writes use database transactions, and logins use JWT.
- **App:** Flutter. Android uses an offline SQLite store; the web build is for local testing.
- **Requirement documents:** `C:\Users\aar25\Desktop\docs\after changes`
  - Scope: `Scopee.docx` (v1.1)
  - SRS: `SRS_revised.docx` (v1.2)
  - SDD: `SDD_revised_short.docx` (v1.2)
  - Each has a matching PDF in `C:\Users\aar25\Desktop\docs`.
- **Test results:** see `TEST_REPORT.md`.

## How to run locally
- `.claude/launch.json` (kept on this PC only, not in the repo) has three entries:
  - `backend`: Atlas, using `smart_khata_backend/.env`.
  - `backend-memory`: in-memory store that resets on every restart. Its `MONGO_URI` points at a closed port (`mongodb://127.0.0.1:1`), so it never writes to a local MongoDB; startup waits about 8 s before falling back.
  - `web`: serves `smart_khata_app/build/web` on port 5173.
- After changing Flutter code, rebuild with `flutter build web --release` in `smart_khata_app`.
- Atlas password: `smart_khata_backend/.env` is gitignored. Never commit it.
  - To change the password: `powershell -ExecutionPolicy Bypass -File smart_khata_backend\scripts\set_atlas_password.ps1`
  - To test the connection: `py -3.13 smart_khata_backend/scripts/check_atlas.py`
- Demo logins (created when the backend starts): owner `admin` / `admin123`, employee `staff` / `staff123`. Change the admin password in the app menu before any demo.

## AI and models in use
- **Voice command understanding:** TF-IDF character n-grams with Logistic Regression.
  - File: `app/ml_models/intent_model.joblib`
  - Trained from `ml/intent_dataset/` on 19 intents.
  - The whole voice system (model + rules) gets 95.4% of 152 new hand-written commands right (`ml/intent_dataset/final_eval.jsonl`, scored once). The model alone: 90.0% ± 2.5% cross-validated on unseen sentence patterns, 96.1% of the commands it is sure of. It asks the user to repeat when it is less than 60% sure.
- **Reading amounts, names and quantities:** rules in `app/services/ai_service.py`. The confirm token carries the exact plan shown to the user; if the data changed before confirming, nothing is saved (409).
- **Restock forecast:** Linear Regression, a moving average, or a threshold rule, depending on how much sales history a product has (`app/services/forecast_service.py`).
- **Speech-to-text and text-to-speech:** on the phone (`speech_to_text`, `flutter_tts`, Urdu `ur_PK`). No cloud AI is used.

## Done
- Documents checked, fixed, and brought in line with the code.
- All functional requirements FR-01 to FR-16 implemented: sales, khata, returns, suppliers (deliveries, payments, history), cash book, attendance, payroll, employees and logins, reports, forecast, backup and restore, offline sync, voice commands with confirmation, and APK updates with a checksum.
- Change-password option for owner and employee.
- Tests:
  - 575 backend tests pass (13 Dec 2026; coverage of `app/services` was 91% at the last coverage run); 73 Flutter tests pass and `flutter analyze` finds no issues (13 Dec). CI fails below 70% coverage of `app/services`.
  - Acceptance suite: 97 of 97 checks pass (rerun 8 Dec 2026) (`scripts/acceptance_test.py --base http://127.0.0.1:8000`, with `backend-memory` running). Run it against an in-memory backend, not Atlas.
- The bugs found during testing are listed in `TEST_REPORT.md`, and all are fixed.
- Unused packages removed (`connectivity_plus`, `passlib`).

## Release and hosting
- **Server:** Render free plan, service `smartkhata-api-fyp` (https://smartkhata-api-fyp.onrender.com), Docker build from `smart_khata_backend/`. Auto-deploys on every push to `main` that changes that folder. Database: MongoDB Atlas; Render's `MONGO_URI` must match the working value in `smart_khata_backend/.env`.
- **Keep-awake ping:** `.github/workflows/keep-alive.yml` asks GitHub for a ping every 10 minutes and keeps trying for 5 minutes when the server refuses (public repo = free Actions). GitHub runs schedules only when it has room: in the first week it ran every 6 to 24 hours, so the server still sleeps between runs and a wake-up takes 20–45 s. A free uptime monitor (UptimeRobot, cron-job.org) pinging every 5–10 minutes would keep it awake; about 744 h a month fits Render's 750 free hours. GitHub pauses scheduled jobs after 60 days without commits: re-enable it in the Actions tab. The app also sends a wake-up request on launch.
- **App updates:** the APK in `smart_khata_backend/app/static/smart_khata.apk` is what phones download. The dashboard checks `/api/app/version` on open and offers the update; users tap Update and Install. Download page for new users: https://smartkhata-api-fyp.onrender.com/download
- **To release:** bump `smart_khata_app/pubspec.yaml` (`x.y.z+N`), `AppConstants.appVersion` / `appVersionCode`, and the `APP_VERSION_NAME` / `APP_VERSION_CODE` defaults in `app/config.py` together; update the release notes in `app/routers/app_update.py`; run `flutter build apk --release`; copy the APK to `app/static/smart_khata.apk`; push to `main`.
- **Signing key:** every APK is signed with `C:\Users\aar25\.android\debug.keystore` (SHA-256 starts 6E:5E:28:88). Backup with restore notes: `C:\Users\aar25\OneDrive\SmartKhata_Signing_Key\`. Without it, installed apps cannot be updated.
- **Current version:** 1.0.0 (build 10, released 14 Dec 2026; build 9 was also 14 Dec, build 8 was 13 Dec). Build 10: stock quantities are rounded for display (`formatQty` in `core/stock_rules.dart`: 0.9000000000000057 shows as 0.9) in Inventory, New Sale, the AI forecast and the supplier list. Build 9: the update dialog fits small screens (the size badge wraps; the dialog scrolls); phones on build 8 or older still draw the old dialog when offered build 9. Until the Play Store release every APK is named 1.0.0; only the build number goes up (Android refuses an update whose build number is not higher). Earlier builds 2 to 4 were named 1.0.1 to 1.0.3.
- `flutter install` uninstalls first and wipes the phone's local data; use `adb install -r <apk>` to update a plugged-in phone and keep its data.

## Done on 30 Nov 2026
- Code review (5 reviewers) and security review of main...feat/voice-model-and-srs-gaps: 15 findings, all fixed with tests (`tests/test_phone_findings.py`).
- Real-phone bugs fixed: Rs.-worth sales ("400 کی چینی" = Rs. 400 of sugar), total balance no longer subtracts advances, update offered only when an APK exists, dashboard placeholder numbers removed.
- Render fixed (wrong Atlas password in its `MONGO_URI`) and deploying from `main`; GitHub CI green.
- Repo cleanup: scratch scripts, machine-specific configs and unused Railway/Procfile files removed; `.gitignore` tidied.
- 1.0.1 to 1.0.2: show/hide password on login, cloud server retried after a cold-start timeout, clean error messages.
- 1.0.3: receipts shared as PDF; monthly customer statement PDF (`GET /api/customers/{id}/statement?month=YYYY-MM`: purchases by product, paid vs on khata, payments, running balance); voice reads "5 س" as 500 and "Ali ka record do" opens his statement; duplicate dashboard card and wrong "today orders" count fixed.
- Build 5 (named 1.0.0): forgotten-password reset with a recovery code (shown at sign-up; menu → Recovery Code for existing users; login → Forgot password?); partner logins with full owner access (menu → Partners; the main owner cannot be removed); app wake-up ping. Checked in the web build against an in-memory backend.

## Done on 4–5 Dec 2026
- Voice system tested on purpose to break it: about 150 commands through the engine and the confirm step. Everything found is fixed with regression tests (`tests/test_voice_break_findings.py`, `smart_khata_app/test/voice_reply_test.dart`); the list is in `TEST_REPORT.md`, item 10.
- `app/services/ai_service.py` rewritten:
  - Reads numbers word by word, and amounts only where money is meant.
  - Matches people on whole words or a full phone number, and asks when two fit.
  - Converts units to the product's unit.
  - Refuses "not", questions, promises, returns and money paid out.
  - Signs the plan into the confirm token.
- Every voice result now says `ok` (true or false).
- Voice screen in the app:
  - Opens empty.
  - Only a short yes confirms; a new command never confirms the waiting one.
  - Follow-up answers must look like an amount or a name.
  - Red or green badge and history tick.
  - Server error reason shown.
- Phone findings (six screenshots), all fixed with tests (`TEST_REPORT.md`, item 11):
  - Customers showed "Cleared PKR -750" for an advance. It now shows "Advance PKR 750", with due and advance totals in the header.
  - "علوی کا خاطہ بتاؤ" gave the shop total. Misspelt khata words are known now, and names match across Urdu and Roman spellings by sound.
  - Inventory showed "All (1)" with the low-stock filter on. Counts now come from the full list.
  - "محمد علی کو … کیش سے دو" was read as a sale. Money given to a customer is explained and not saved; "cash se" only names the wallet.
  - A 17,000 payment against 16,250 due became an advance without a word. Voice and the payment dialog now say how much becomes an advance.
  - POS let 38 Desi Ghee be sold with 25 in stock. The + button stops at the stock.
- Salary paid twice (voice, then Payroll). Decided from the documents (SRS Table 4.16 `pay_salary`, UC-07, FR-07, SDD): salary is paid only from a finalized payroll month.
  - Voice "Bilal ki tankhwah cash se de do" pays Bilal's finalized payroll line at the payroll amount. Otherwise it explains and saves nothing: month not finalized, a different amount, already paid, or salary said as an expense.
  - The Payroll screen pays one salary at a time or all that are left, never one already paid. A month with a paid salary cannot be reopened.
  - New endpoint: `POST /api/payroll/{id}/lines/{employee_id}/pay`.
- Checked in the web build against the in-memory backend: Customers, POS, Inventory, and Payroll (one salary paid by voice, the other from the screen).
- Released as build 6 (named 1.0.0): phones get it through the in-app update (dashboard → Update).

## Done on 6–7 Dec 2026
- Voice system broken on purpose again, in three more rounds (three probe sets of 210 commands, plus single checks). Everything found is fixed with regression tests (`tests/test_voice_round2.py`, 188 tests); the list is in `TEST_REPORT.md`, item 12. Highlights:
  - A payment or expense said for an earlier day ("Ali ne kal 500 diye", "5 tarikh ko") is saved on that day, and the confirm message shows the date. Sales, stock and supplier payments, which have no other date, say they go in today.
  - Broken goods ("2 anday toot gaye") are no longer offered as a sale. Goods from a supplier point to the Delivery button, so stock is not added twice.
  - Reports and the dashboard count Pakistan days (a sale at 1:30 am was counted on the day before).
  - Two Confirm taps that reach the server together save the entry once and return 409, not 500.
  - Two people in one command, a product word inside a customer's name, English word order ("Hamza Traders paid 5000"), "chai pani", "pauna kilo", someone's phone number, and a report for a date of the month.
- Pushed to `main` as `a74d084` on 7 Dec: CI run #24 passed, and the phone confirmed Render serves it ("chai pani 300" is filed as operations).
- Keep-alive ping: run #13 failed when Render refused three pings within 45 s. It now keeps trying for 5 minutes and logs why it failed (commit `b4d72e1`, pushed 7 Dec; run #14 passed).
- The intent model was not retrained: 37 extra training sentences made held-out accuracy lower on all 5 paired seeds (5 points on average), so they were dropped and the rules handle those phrasings. The model stayed at 89.4% ± 1.9% (retrained on 8 Dec with a wider normaliser: see Done on 8 Dec).
- Fifth voice round (7 Dec evening), from a phone screenshot: "tell me alis remaining balance" got every customer's total instead of Ali's balance. That and the English phrasings like it are fixed with 41 more regression tests (`tests/test_voice_round2.py`, now 229); the list is in `TEST_REPORT.md`, item 13. Highlights:
  - A name typed with an 's' ("alis balance", "Ali Razas balance") finds that customer. A name the shop does not have ("sajid's balance") is no longer answered with the total.
  - "total balance of all customers" is no longer offered as a new customer. The total names the three customers who owe the most, and "how much do i owe" gives what the shop owes its suppliers.
  - "noor paid 200 today" was offered as an expense and "bilal paid 200 today" as attendance; both are payments now. "paid ali 500" (money going out) is explained and not saved.
  - English questions ("did ali pay 500", "what is bilal's salary") are no longer offered as a payment or a salary payment.

## Done on 7–8 Dec 2026 (released in build 7)
- From four phone screenshots (details in `TEST_REPORT.md`, item 14):
  - Reports no longer shows Rs. 0 when one of its three requests fails: each tab loads on its own and says when it could not load. The report totals on the server no longer fail on records with empty fields. Which record broke the live summary is not confirmed (it needs the Render log from when Reports was opened).
  - One add button on Customers & Khata and on Inventory (the round one at the bottom). The POS search has no QR icon.
  - Add Stock asks for the buying price, the selling price and the wallet that paid. The buying price becomes the quantity-weighted average. Supplier deliveries still record the newest buying price, as SDD 6.2 says (the owner kept it on 8 Dec). The payment is a `purchases` entry in the Cash Book, not counted in profit.
  - A product's options sheet scrolls on short phones, and the Inventory banner fits a 360 px phone.
- Design and plan: `docs/superpowers/specs/2026-12-07-add-stock-average-price-design.md`, `docs/superpowers/plans/2026-12-07-add-stock-average-price.md`.
- Acceptance TC-16 no longer fails for runs between 00:00 and 05:00 Pakistan time.

## Done on 8 Dec 2026 (released in build 7)
- **New customers by voice, with their details** (details in `TEST_REPORT.md`, item 16). "naya customer Usman Ghani" now asks, one at a time, for the phone, the address and any old udhaar; "nahi" skips one, and details said at once are not asked again. Only the new app (build 7) gets the questions; older apps get the confirm card straight away. A known customer's details can be changed by voice ("Ali ka naya number 0300…", "Ali ka pata Main Bazar likho"): the card shows old → new and saves only on Confirm. Design: `docs/superpowers/specs/2026-12-08-voice-customer-details-design.md`.
- **Four review findings fixed** (item 15): prices of NaN or Infinity from other clients are refused (422); the Add Stock dialog frees its text boxes; its choices show their whole label on a 375 px phone; the Reports cash book list shows the Pakistan date.
- **Voice accuracy above 95%** (item 17): the whole system went from 92.8% to 95.4% on 152 new commands written before any change. The normaliser now knows Punjabi, regional and English words and spoken numbers, and the app's model is trained on every sentence pattern. Re-run with `py -3.13 ml/intent_dataset/system_eval.py`.

## Done on 9–13 Dec 2026 (released in build 8)
- **Build 7 phone findings** (`TEST_REPORT.md`, item 18): the Cash card follows the chosen period; "نیا کسٹمر ایڈ کرو" asks for the name instead of taking ایڈ as one; a phone answer heard only in part ("300ز") is asked again for all 11 digits instead of being lost. On 13 Dec: the wallet sheet opens fully and its button works; phone numbers can be said in words ("zero three double zero ..."); English and Punjabi new-customer commands get the same questions. The dashboard's This Week, This Month and All Time cards use the server's totals, so every order counts, not only the latest 100 (`TEST_REPORT.md`, item 19). The server parts go live with the next push; the Cash card and the phone answer need build 8.

## Demo stores in the live database (13 Dec 2026)
- Five stores were added to Atlas for the SRS/SDD demo, each its own account: Bismillah Kiryana Store and Al-Rehman Kiryana (Sahiwal), Madina General Store (Faisalabad), and two agricultural supply shops, Kissan Zarai Markaz (Sahiwal) and Pak Zarai Store (Faisalabad). They hold 14 to 28 products with Urdu names, suppliers and purchase orders, customers of every type with khata, staff with attendance and a paid November payroll, expenses, returns and 60 days of orders (2,357 in all) for the restock forecast.
- Made by `smart_khata_backend/scripts/seed_stores.py`: the stores are built in memory through the server's own API, one simulated day at a time, then copied to Atlas. `--remove` deletes them again (every seeded shop is tagged `srs-demo-5-stores`); the Tariq demo store is not touched. Test: `tests/test_seed_stores.py`.
- Owner and staff logins are in `smart_khata_backend/scripts/seed_logins.local.txt`, which git ignores.

## Still to do
1. **Re-test on the phones** after updating to build 7 (dashboard → Update): Add Stock prices and wallet, Reports, "naya customer …" with its questions, and from build 6: PDF receipt, monthly statement, voice ("500 کے چاول", "record do", "Ali ka khata batao", salary, "tell me alis remaining balance"), the six phone findings, Payroll PAY per salary, partners, recovery code, printer, offline sync.
2. **TC-23 usability session** with 5 shopkeepers (manual; see the SDD).
3. **Change the Atlas password** after the demo (it was shared in a chat), then update `.env` and Render's `MONGO_URI`.
4. CLAUDE.md in the repo root is empty and untracked. Check with the user.
5. Decide whether the app needs a way to give a customer's advance back (a refund). Today the advance stays on the khata until it is used; voice names it and says a refund is not recorded yet.
6. Optional: set up a free uptime monitor so the server never sleeps (see Release and hosting).
7. **Check the Render log** from when Reports showed Rs. 0 (a Traceback near `/api/reports/summary` or `/api/forecast`), to confirm which record broke it.
8. Optional: collect real commands from shopkeepers in `ml/intent_dataset/field_phrases.jsonl`; the accuracy sets were written by the developer.

## Possible future work (for the report)
- Silent updates need the Play Store (USD 25 developer account and a proper release key).
- Password recovery is by code only; e-mail or SMS reset would need a paid or third-party service.
- Render free plan: one service, 750 hours a month; a paid plan or another host is needed for more.
