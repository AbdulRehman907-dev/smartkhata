# Smart Khata voice-command dataset and intent model

The voice pipeline is: **speech → text** (phone speech recognition) → **intent**
(this trained model) → **entities** (rule-based extractors for product, quantity,
customer, amount, wallet in `app/services/ai_service.py`) → **confirmation** →
action. Commands below **0.60** confidence are asked to be repeated (SRS FR-05).

## Intents (19)

| SRS Table 4.16 | Also supported by the app |
|---|---|
| check_stock, create_order, check_balance, record_payment, add_expense, add_stock, mark_attendance, run_report, pay_salary, generate_bill | supplier_payment, whatsapp_reminder, call_customer, calculate_change, add_customer, add_product, check_price, restock_list, **unknown** (anything else) |

## Files

| File | Purpose |
|---|---|
| `lexicon.py` | Products, quantities, units, amounts, customers, employees, suppliers, wallets, categories, statuses, periods, phones — in Urdu script, Roman Urdu/Punjabi and English, with real spelling variants |
| `templates.py` | Sentence patterns per intent in 5 styles: `ur` Urdu script, `rur` Roman Urdu, `en` English, `pa` Roman Punjabi, `mix` code-mixed |
| `generate.py` | Fills the patterns, adds filler words ("bhai", "zara", "please"), records exact entity spans and BIO tags, writes `data/train|val|test.jsonl` |
| `validate.py` | Checks spans, BIO tags, labels, no sentence in two splits |
| `baseline.py` | Simple reference model (TF-IDF + Logistic Regression, no normalisation) |
| `train.py` | Trains, calibrates and saves the model used by the backend (`app/ml_models/intent_model.joblib` + `.json` with its metrics) |
| `cross_validate.py` | Repeats the evaluation over 5 random splits — **the number to report** |
| `field_phrases.jsonl` | (you create it) real sentences heard from shopkeepers |

## How the evaluation works

Whole **sentence patterns** are held out for validation and test, so the test
score shows how the model copes with phrasings it has never seen, not memorised
ones. Every language style is represented in the test set.

Current results (`data/cross_validation.json`, 5 splits, unseen patterns):

- Accuracy **89.4% ± 1.9%**, macro-F1 **89.0% ± 2.0%** (Urdu script 94.4%)
- 86.4% of commands are above the 0.60 threshold, and **95.8%** of those are correct
- Prediction time ≈ 2 ms per command; model size ≈ 0.5 MB (runs on Render's free tier)

On sentences close to the training patterns accuracy is close to 100%; the
held-out-pattern score is the strict, honest figure.

**Tried and not kept (Dec 2026):** 37 extra patterns for phrasings the model was
unsure of in the voice break tests. Held-out accuracy fell on all 5 paired seeds
(by 5 points on average), and 4 commands the current model gets right fell below
the threshold. The rules in `app/services/ai_service.py` handle those phrasings
instead. Comparing two template sets is noisy: one random generator is shared
across intents, so adding patterns to one intent changes which patterns are held
out for every intent after it. Compare over several seeds, the same for both sets.

## Retraining (seconds)

```powershell
cd smart_khata_backend
py -3.13 ml/intent_dataset/generate.py --per-intent 240
py -3.13 ml/intent_dataset/validate.py
py -3.13 ml/intent_dataset/train.py
py -3.13 ml/intent_dataset/cross_validate.py   # optional: report numbers
py -3.13 -m pytest -q                          # make sure the app still works
```

The model does **not** learn on its own from users; it changes only when you
retrain it. That is deliberate: wrong or misheard commands can never silently
teach it mistakes.

## Adding real shopkeeper phrases

1. The backend saves commands it was unsure about (confidence below 0.75 or
   `unknown`). The owner can list them at `GET /api/ai/feedback`.
2. Review them and write each with its correct intent into
   `field_phrases.jsonl`, one JSON object per line:

   ```json
   {"text": "bhai do kilo chini Aslam ke khate mein", "intent": "create_order", "lang": "rur"}
   {"text": "aaj ki dihari kitni bani", "intent": "run_report", "lang": "rur", "split": "test"}
   ```

   `split` is optional (default `train`); put some real phrases in `test` to
   measure accuracy on real speech. Entities are optional for intent training.
3. Run the retraining commands above.

## Adding a new command

Add a list of patterns under a new intent name in `templates.py` (aim for 15+
patterns across the 5 styles), add any new slot words to `lexicon.py`, retrain,
and add an `elif predicted == "<intent>":` branch in `ai_service.py`.
