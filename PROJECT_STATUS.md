# Smart Khata: project status and handoff

Last updated: 30 Nov 2026 · Branch: `feat/voice-model-and-srs-gaps` (all work committed, **not pushed**, not merged to `main` yet)

## What the project is
- **Backend:** FastAPI on Python 3.13 (`py -3.13`), using MongoDB Atlas through Motor. Each shop's data is kept separate, writes use database transactions, and logins use JWT.
- **App:** Flutter. Android uses an offline SQLite store; the web build is for local testing.
- **Requirement documents:** `C:\Users\aar25\Desktop\docs`
  - Scope: `Scopee.docx` (v1.1)
  - SRS: `SRS_revised.docx` (v1.2)
  - SDD: `SDD_revised_short.docx` (v1.2)
  - Each has a matching PDF.
- **Test results:** see `TEST_REPORT.md`.

## How to run locally
- `.claude/launch.json` has three entries:
  - `backend`: Atlas, using `smart_khata_backend/.env`.
  - `backend-memory`: in-memory store that resets on every restart.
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
  - 89.4% cross-validated accuracy (94% on Urdu script). It asks the user to repeat when it is less than 60% sure.
- **Reading amounts, names and quantities:** rules in `app/services/ai_service.py`.
- **Restock forecast:** Linear Regression, a moving average, or a threshold rule, depending on how much sales history a product has (`app/services/forecast_service.py`).
- **Speech-to-text and text-to-speech:** on the phone (`speech_to_text`, `flutter_tts`, Urdu `ur_PK`). No cloud AI is used.

## Done
- Documents checked, fixed, and brought in line with the code.
- All functional requirements FR-01 to FR-16 implemented: sales, khata, returns, suppliers (deliveries, payments, history), cash book, attendance, payroll, employees and logins, reports, forecast, backup and restore, offline sync, voice commands with confirmation, and APK updates with a checksum.
- Change-password option for owner and employee.
- Tests:
  - 95 backend tests pass, covering 84% of `app/services`. CI fails below 70%.
  - Acceptance suite: 97 of 97 checks pass (`scripts/acceptance_test.py --base http://127.0.0.1:8001`). Run it against an in-memory backend, not Atlas.
- The bugs found during testing are listed in `TEST_REPORT.md`, and all are fixed.
- Unused packages removed (`connectivity_plus`, `passlib`).

## Done on 30 Nov 2026 (not committed yet)
- Code review (5 reviewers) and security review of main...feat/voice-model-and-srs-gaps: 15 findings, all fixed with tests (tests/test_phone_findings.py).
- Real-phone bugs fixed: Rs.-worth sales ("400 کی چینی" = Rs. 400 of sugar), total balance no longer subtracts advances, update offered only when an APK exists (APP_VERSION_CODE / APP_VERSION_NAME settings), dashboard placeholder numbers removed.
- The phones talk to the Render server (smartkhata-api-fyp.onrender.com), which runs the OLD main code. The Urdu voice failures seen on the phone are already fixed on this branch; they reach the phones only after merge + push + Render deploy.
- Flutter analyzer: no issues. Acceptance: 97/97. Web build tested in the browser (voice report, payment, cancel, credit sale).

## Still to do
1. **Commit** the 30 Nov fixes (ask the user first).
2. **Merge and push** when the user approves, so Render redeploys. Never commit .env or Smart_Khata_Session_Report.docx.
3. **Build a new APK** and copy it to the server path in app/routers/app_update.py; bump pubspec version, AppConstants.appVersionCode and APP_VERSION_CODE together. Install it on the second phone (it still runs an old APK with mock numbers).
4. **Re-test on the phones** after deploy: voice, printer, APK update, offline sync.
5. **TC-23 usability session** with 5 shopkeepers (manual; see the SDD).
6. CLAUDE.md in the repo root is empty and untracked. Check with the user.
