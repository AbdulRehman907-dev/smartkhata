"""Trains the voice-command intent classifier and saves it for the backend.

    py -3.13 ml/intent_dataset/generate.py     # (re)build the dataset
    py -3.13 ml/intent_dataset/validate.py     # check it
    py -3.13 ml/intent_dataset/train.py        # train, evaluate, save

Steps:
 1. Text is normalised with app/services/intent_model.normalise (the same
    function the backend uses at run time).
 2. Model settings are chosen on the validation set.
 3. A temperature is fitted on the validation set so the confidence scores
    are calibrated and the 0.60 threshold of SRS FR-05 is meaningful.
 4. The final model is trained on train + validation and scored once on the
    held-out test set (sentence patterns never seen in training).
 5. The model the app uses is then trained again on every pattern (train +
    validation + test), with the same settings and temperature, and saved to
    app/ml_models/intent_model.joblib. Its metrics in intent_model.json are the
    held-out ones from step 4; full results go to data/model_results.json.
"""
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score, log_loss
from sklearn.pipeline import make_pipeline

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1]
sys.path.insert(0, str(BACKEND))
from app.services.intent_model import (  # noqa: E402
    normalise, MODEL_DIR, MODEL_PATH, META_PATH, CONFIDENCE_THRESHOLD,
)

DATA = HERE / "data"
ARGS = None


def load(split):
    return [json.loads(l) for l in (DATA / f"{split}.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]


def build(ngram, C):
    return make_pipeline(
        TfidfVectorizer(analyzer="char_wb", ngram_range=ngram, sublinear_tf=True),
        LogisticRegression(max_iter=5000, C=C),
    )


def scale(proba, t):
    logits = np.log(np.clip(proba, 1e-12, 1.0)) / t
    p = np.exp(logits - logits.max(1, keepdims=True))
    return p / p.sum(1, keepdims=True)


def main():
    global DATA
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(DATA))
    ap.add_argument("--no-save", action="store_true", help="evaluate only (used by cross_validate.py)")
    args = ap.parse_args()
    DATA = Path(args.data)
    train, val, test = load("train"), load("val"), load("test")
    labels = json.loads((DATA / "labels.json").read_text(encoding="utf-8"))["intents"]
    Xtr, ytr = [normalise(r["text"]) for r in train], [r["intent"] for r in train]
    Xva, yva = [normalise(r["text"]) for r in val], [r["intent"] for r in val]
    Xte, yte = [normalise(r["text"]) for r in test], [r["intent"] for r in test]

    # 1. choose settings on validation
    best = None
    for ngram in [(1, 4), (2, 5), (2, 6)]:
        for C in [3, 10, 30, 100]:
            m = build(ngram, C).fit(Xtr, ytr)
            f1 = f1_score(yva, m.predict(Xva), average="macro")
            if best is None or f1 > best[0]:
                best = (f1, ngram, C, m)
    val_f1, ngram, C, m = best
    print(f"Chosen: char n-grams {ngram}, C={C} (validation macro-F1 {val_f1:.3f})")

    # 2. calibrate confidence with a temperature fitted on validation
    pva = m.predict_proba(Xva)
    yidx = [list(m.classes_).index(y) for y in yva]
    temps = np.linspace(0.2, 2.0, 37)
    temperature = float(min(temps, key=lambda t: log_loss(yidx, scale(pva, t), labels=range(len(m.classes_)))))
    print(f"Temperature: {temperature:.2f}")

    # 3. final model on train + validation, scored once on test
    final = build(ngram, C).fit(Xtr + Xva, ytr + yva)
    pte = scale(final.predict_proba(Xte), temperature)
    pred = final.classes_[pte.argmax(1)]
    conf = pte.max(1)
    acc = accuracy_score(yte, pred)
    macro = f1_score(yte, pred, average="macro")
    by_lang = defaultdict(lambda: [0, 0])
    for r, p in zip(test, pred):
        by_lang[r["lang"]][0] += int(p == r["intent"])
        by_lang[r["lang"]][1] += 1
    hi = conf >= CONFIDENCE_THRESHOLD
    acc_hi = accuracy_score(np.array(yte)[hi], pred[hi]) if hi.any() else 0.0
    wrong_lo = float(((pred != np.array(yte)) & ~hi).sum() / max(1, (pred != np.array(yte)).sum()))
    cm = confusion_matrix(yte, pred, labels=labels)
    confusions = sorted(((labels[i], labels[j], int(cm[i, j])) for i in range(len(labels))
                         for j in range(len(labels)) if i != j and cm[i, j]), key=lambda t: -t[2])[:10]

    print(f"\nTest: {len(test)} examples (sentence patterns never seen in training)")
    print(f"Accuracy {acc:.3f}   Macro-F1 {macro:.3f}")
    print("By language:", {k: round(v[0] / v[1], 3) for k, v in sorted(by_lang.items())})
    print(f"Confidence >= {CONFIDENCE_THRESHOLD}: {hi.mean():.1%} of commands, accuracy {acc_hi:.3f}")
    print(f"Mistakes caught by the threshold (asked to repeat): {wrong_lo:.1%}")
    print("Top confusions:", confusions)
    print()
    print(classification_report(yte, pred, labels=labels, digits=3, zero_division=0))

    if args.no_save:
        print("RESULT_JSON " + json.dumps({"accuracy": acc, "macro_f1": macro, "acc_above": float(acc_hi), "share_above": float(hi.mean()), "caught": wrong_lo, "by_lang": {k: v[0] / v[1] for k, v in by_lang.items()}}))
        return

    # 4. save: the app's model learns every pattern; the scores above stay the held-out ones
    shipped = build(ngram, C).fit(Xtr + Xva + Xte, ytr + yva + yte)
    MODEL_DIR.mkdir(exist_ok=True)
    joblib.dump(shipped, MODEL_PATH, compress=3)
    meta = {
        "model": f"TF-IDF character {ngram[0]}-{ngram[1]} grams + Logistic Regression (C={C})",
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "intents": list(shipped.classes_),
        "temperature": round(temperature, 3),
        "threshold": CONFIDENCE_THRESHOLD,
        "train_examples": len(train) + len(val) + len(test),
        "scored_on": "a model trained without the test patterns (train + validation)",
        "test_examples": len(test),
        "test_accuracy": round(acc, 4),
        "test_macro_f1": round(macro, 4),
        "test_accuracy_by_language": {k: round(v[0] / v[1], 4) for k, v in by_lang.items()},
        "share_above_threshold": round(float(hi.mean()), 4),
        "accuracy_above_threshold": round(float(acc_hi), 4),
        "mistakes_caught_by_threshold": round(wrong_lo, 4),
    }
    META_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    (DATA / "model_results.json").write_text(json.dumps({
        **meta, "top_confusions": confusions,
        "per_intent": classification_report(yte, pred, labels=labels, output_dict=True, zero_division=0),
        "confusion_matrix": {"labels": labels, "matrix": cm.tolist()},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {MODEL_PATH.relative_to(BACKEND)} ({MODEL_PATH.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
