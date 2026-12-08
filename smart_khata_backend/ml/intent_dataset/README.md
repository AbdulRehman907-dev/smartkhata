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
| `fresh_eval.jsonl`, `final_eval.jsonl` | 152 hand-written commands each (8 per intent, all 5 styles), never used for training |
| `system_eval.py` | Scores the whole voice system (model + rules) on those two sets in a seeded in-memory shop |

## How the evaluation works

Whole **sentence patterns** are held out for validation and test, so the test
score shows how the model copes with phrasings it has never seen, not memorised
ones. Every language style is represented in the test set.

Current results (8 Dec 2026):

| Measure | Before | Now |
|---|---|---|
| Whole system on `final_eval.jsonl` (written before any change, scored once at the end) | 92.8% | **95.4%** (145/152) |
| Whole system on `fresh_eval.jsonl` (development set: its mistakes guided the synonyms) | 90.1% | 97.4% (148/152) |
| Model alone, 5-split cross-validation on unseen patterns (`data/cross_validation.json`) | 89.4% ± 1.9% | **90.0% ± 2.5%**, macro-F1 89.6% |
| Commands above the 0.60 threshold, and how many of those are right | 86.4% at 95.8% | 87.8% at **96.1%** |

"Whole system" is what a shopkeeper gets (`py -3.13 ml/intent_dataset/system_eval.py`). A command
counts as right only with the labelled intent; "please repeat" counts as wrong. Of the 7 misses on the
final set, 2 asked to repeat and 5 were a wrong guess, which saves nothing until the user confirms it.
Both sets were written by the developer, not by shopkeepers, so they measure new phrasings, not new
speakers; real phrases in `field_phrases.jsonl` would be the stronger test.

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

**What raised it (Dec 2026):**
- `normalise()` glosses Punjabi, regional and English words to the word the training sentences use
  ("kinni" → kitna, "vikri" → sale, "bhaao" → rate, "wages" → tankhwah, "ring" → call), and spoken
  numbers ("paanch sau", "three", "ہزار") to 0, like digits. "do" (two / give) is left out on purpose.
- `train.py` scores the model trained without the test patterns, then saves one trained on every
  pattern with the same settings, so the app's model has seen every phrasing.
- Word n-grams next to the character n-grams scored lower (88.7%) and were not kept.
- With the new model three probe commands changed; the rules now handle them, with tests: "paani ka
  bill 900" (an expense, not a bill), "2 kilo cheeni wapas aayi" (a return, not new stock) and
  "2 ande do, purane toot gaye the" (a sale).

## Retraining (seconds)

```powershell
cd smart_khata_backend
py -3.13 ml/intent_dataset/generate.py --per-intent 240
py -3.13 ml/intent_dataset/validate.py
py -3.13 ml/intent_dataset/train.py
py -3.13 ml/intent_dataset/cross_validate.py   # optional: report numbers
py -3.13 ml/intent_dataset/system_eval.py      # whole system on the hand-written sets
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
