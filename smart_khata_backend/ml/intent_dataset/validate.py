"""Checks the generated dataset before training.

    py -3.13 ml/intent_dataset/validate.py

Fails (exit 1) if any entity span does not match its text, a BIO tag is
inconsistent, a label is unknown, a sentence appears in two splits, or an
intent is missing from a split.
"""
import json
import sys
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
labels = json.loads((DATA / "labels.json").read_text(encoding="utf-8"))
INTENTS, ENTITY_LABELS, BIO = set(labels["intents"]), set(labels["entity_labels"]), set(labels["bio_labels"])

errors = []
texts = {}
for split in ("train", "val", "test"):
    rows = [json.loads(l) for l in (DATA / f"{split}.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    missing = INTENTS - {r["intent"] for r in rows}
    if missing:
        errors.append(f"{split}: no examples for {sorted(missing)}")
    for r in rows:
        if r["intent"] not in INTENTS:
            errors.append(f"{r['id']}: unknown intent {r['intent']}")
        for e in r["entities"]:
            if e["label"] not in ENTITY_LABELS:
                errors.append(f"{r['id']}: unknown entity label {e['label']}")
            if r["text"][e["start"]:e["end"]] != e["text"]:
                errors.append(f"{r['id']}: span {e['start']}-{e['end']} is {r['text'][e['start']:e['end']]!r}, expected {e['text']!r}")
        if len(r["tokens"]) != len(r["bio"]):
            errors.append(f"{r['id']}: tokens and BIO tags differ in length")
        prev = "O"
        for tag in r["bio"]:
            if tag not in BIO:
                errors.append(f"{r['id']}: unknown BIO tag {tag}")
            if tag.startswith("I-") and prev[2:] != tag[2:]:
                errors.append(f"{r['id']}: {tag} does not follow B-/I- of the same label")
            prev = tag
        key = r["text"].lower().strip(" ?؟")
        if key in texts and texts[key] != split:
            errors.append(f"{r['id']}: sentence also appears in {texts[key]}")
        texts[key] = split
    print(f"{split:5s} {len(rows):5d} examples, {sum(len(r['entities']) for r in rows):5d} entities, "
          f"intents {dict(sorted(Counter(r['intent'] for r in rows).items()))}")

if errors:
    print(f"\n{len(errors)} problems:")
    for e in errors[:30]:
        print("  -", e)
    sys.exit(1)
print("\nDataset is valid.")
