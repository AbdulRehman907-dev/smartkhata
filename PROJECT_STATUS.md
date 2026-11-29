# Smart Khata: project status and handoff

Last updated: 29 Nov 2026 · Branch: `feat/voice-model-and-srs-gaps` (all work committed, **not pushed**, not merged to `main` yet)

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
  - 87% test accuracy. It asks the user to repeat when it is less than 60% sure.
- **Reading amounts, names and quantities:** rules in `app/services/ai_service.py`.
- **Restock forecast:** Linear Regression, a moving average, or a threshold rule, depending on how much sales history a product has (`app/services/forecast_service.py`).
- **Speech-to-text and text-to-speech:** on the phone (`speech_to_text`, `flutter_tts`, Urdu `ur_PK`). No cloud AI is used.

## Done
- Documents checked, fixed, and brought in line with the code.
- All functional requirements FR-01 to FR-16 implemented: sales, khata, returns, suppliers (deliveries, payments, history), cash book, attendance, payroll, employees and logins, reports, forecast, backup and restore, offline sync, voice commands with confirmation, and APK updates with a checksum.
- Change-password option for owner and employee.
- Tests:
  - 74 backend tests pass, covering 84% of `app/services`. CI fails below 70%.
  - Acceptance suite: 97 of 97 checks pass (`scripts/acceptance_test.py --base http://127.0.0.1:8001`). Run it against an in-memory backend, not Atlas.
- The bugs found during testing are listed in `TEST_REPORT.md`, and all are fixed.
- Unused packages removed (`connectivity_plus`, `passlib`).

## Still to do
1. **Code review** of `main...feat/voice-model-and-srs-gaps`. It was started but interrupted before any findings were reported. Run `/code-review`.
2. **Security review.** Run `/security-review`, and let the Security Guidance plugin check edits.
3. **Test on a real Android phone:** voice input, printer, APK update install, and offline sync.
4. **TC-23 usability session** with 5 shopkeepers (manual; see the SDD).
5. **Small cleanups:**
   - Analyzer warning at `smart_khata_app/lib/screens/pos_screen.dart:50` (`dead_null_aware_expression`).
   - The update dialog appears on every app start in the web build.
6. **Merge and push.** When the user approves, merge the branch into `main`, then push. Never commit `.env` or `Smart_Khata_Session_Report.docx` (the user's own file).
7. `CLAUDE.md` in the repo root is untracked. Check with the user before committing it.
