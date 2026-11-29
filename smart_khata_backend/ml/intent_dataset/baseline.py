"""Baseline intent classifier: TF-IDF character n-grams + Logistic Regression.

    py -3.13 ml/intent_dataset/baseline.py

Gives the reference score the fine-tuned BERT model must beat, and checks the
0.60 confidence threshold of SRS FR-05 (commands below it are asked again).
Results are written to data/baseline_results.json for the report.
"""
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.pipeline import make_pipeline

DATA = Path(__file__).resolve().parent / "data"
THRESHOLD = 0.60


def load(split):
    return [json.loads(l) for l in (DATA / f"{split}.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]


train, val, test = load("train") + [], load("val"), load("test")
labels = json.loads((DATA / "labels.json").read_text(encoding="utf-8"))["intents"]

model = make_pipeline(
    TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), min_df=1, sublinear_tf=True),
    LogisticRegression(max_iter=3000, C=10.0),
)
model.fit([r["text"] for r in train + val], [r["intent"] for r in train + val])

X = [r["text"] for r in test]
y = [r["intent"] for r in test]
proba = model.predict_proba(X)
pred = model.classes_[proba.argmax(1)]
conf = proba.max(1)

acc = accuracy_score(y, pred)
macro_f1 = f1_score(y, pred, average="macro")
by_lang = defaultdict(lambda: [0, 0])
for r, p in zip(test, pred):
    by_lang[r["lang"]][0] += int(p == r["intent"])
    by_lang[r["lang"]][1] += 1

confident = conf >= THRESHOLD
acc_confident = accuracy_score(np.array(y)[confident], pred[confident]) if confident.any() else 0.0
unknown_idx = [i for i, t in enumerate(y) if t == "unknown"]

cm = confusion_matrix(y, pred, labels=labels)
confusions = sorted(
    ((labels[i], labels[j], int(cm[i, j])) for i in range(len(labels)) for j in range(len(labels)) if i != j and cm[i, j]),
    key=lambda t: -t[2],
)[:8]

print(f"Test examples: {len(test)} (phrasings never seen in training)")
print(f"Accuracy {acc:.3f}   Macro-F1 {macro_f1:.3f}")
print("By language:", {k: f"{v[0] / v[1]:.2f}" for k, v in sorted(by_lang.items())})
print(f"Below {THRESHOLD} confidence (would be asked to repeat): {(~confident).mean():.1%}; "
      f"accuracy on the rest: {acc_confident:.3f}")
print("Most common confusions (true -> predicted, count):", confusions)
print()
print(classification_report(y, pred, labels=labels, digits=3, zero_division=0))

results = {
    "model": "TF-IDF char 2-5 grams + LogisticRegression",
    "test_examples": len(test),
    "accuracy": round(acc, 4),
    "macro_f1": round(macro_f1, 4),
    "accuracy_by_language": {k: round(v[0] / v[1], 4) for k, v in by_lang.items()},
    "threshold": THRESHOLD,
    "share_below_threshold": round(float((~confident).mean()), 4),
    "accuracy_above_threshold": round(float(acc_confident), 4),
    "top_confusions": confusions,
    "per_intent": classification_report(y, pred, labels=labels, output_dict=True, zero_division=0),
}
(DATA / "baseline_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
