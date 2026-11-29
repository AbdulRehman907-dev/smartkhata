"""Builds the Smart Khata intent + entity dataset.

    py -3.13 ml/intent_dataset/generate.py            # writes data/*.jsonl
    py -3.13 ml/intent_dataset/generate.py --per-intent 220

Output (JSON Lines, one example per line):
    {"id", "text", "intent", "lang", "template_id", "source",
     "entities": [{"start", "end", "label", "value", "text"}],
     "tokens": [...], "bio": [...]}

Splits are made by TEMPLATE, not by sentence: about 20% of each intent's
templates are held out for the test set, so the test score shows how well
the model handles phrasings it has never seen. Real phrases collected from
shopkeepers go in field_phrases.jsonl and are merged in (see README.md).
"""
import argparse
import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

from lexicon import SLOTS, ENTITY_LABELS
from templates import TEMPLATES, INTENTS

HERE = Path(__file__).resolve().parent
OUT = HERE / "data"
SLOT_RE = re.compile(r"\{(\w+)\}")

# Natural filler words shopkeepers add around commands
FILLERS = {
    "ur": {"pre": ["بھائی", "ذرا", "جی", "اچھا", "سنو"], "post": ["جلدی", "بھائی", "پلیز", "جی"]},
    "rom": {"pre": ["bhai", "zara", "acha", "jee", "sun", "yaar", "haan"], "post": ["please", "jaldi", "bhai", "jee", "yaar"]},
    "en": {"pre": ["please", "okay", "hey", "quickly"], "post": ["please", "now", "quickly"]},
}


def script_for(lang: str, rng: random.Random) -> str:
    if lang == "ur":
        return "ur"
    if lang == "en":
        return "en"
    if lang == "mix":
        return rng.choice(["rom", "rom", "en"])
    return "rom"


def fill(template: str, lang: str, rng: random.Random):
    """Fills one template; returns (text, entities) with exact character spans."""
    text, entities, pos = "", [], 0
    used_values = {}
    filled = {}  # a slot used twice in one template repeats the same word
    for m in SLOT_RE.finditer(template):
        text += template[pos:m.start()]
        slot = m.group(1)
        label, vocab = SLOTS[slot]
        base = slot.rstrip("2")
        if slot in filled:
            entry, surface = filled[slot]
        else:
            # keep the second product/qty different from the first
            choices = [e for e in vocab if e["value"] != used_values.get(base)] if slot.endswith("2") else vocab
            entry = rng.choice(choices)
            used_values.setdefault(base, entry["value"])
            script = script_for(lang, rng)
            surface = rng.choice(entry.get(script) or entry["rom"])
            filled[slot] = (entry, surface)
        start = len(text)
        text += surface
        entities.append({"start": start, "end": len(text), "label": label, "value": entry["value"], "text": surface})
        pos = m.end()
    text += template[pos:]
    return text, entities


def augment(text: str, entities: list, lang: str, rng: random.Random):
    """Adds filler words and light casing/punctuation noise, shifting spans."""
    key = "ur" if lang == "ur" else ("en" if lang == "en" else "rom")
    if rng.random() < 0.35:
        pre = rng.choice(FILLERS[key]["pre"]) + " "
        text = pre + text
        entities = [{**e, "start": e["start"] + len(pre), "end": e["end"] + len(pre)} for e in entities]
    if rng.random() < 0.25:
        text = text + " " + rng.choice(FILLERS[key]["post"])
    if key != "ur" and rng.random() < 0.3:
        text = text.lower()
        entities = [{**e, "text": text[e["start"]:e["end"]]} for e in entities]
    if rng.random() < 0.2:
        text = text + ("؟" if key == "ur" else "?")
    return text, entities


def to_bio(text: str, entities: list):
    """Whitespace tokens with BIO tags (models re-align to their own tokenizer)."""
    tokens, tags = [], []
    for m in re.finditer(r"\S+", text):
        s, e = m.start(), m.end()
        tag = "O"
        for ent in entities:
            if s >= ent["start"] and e <= ent["end"]:
                tag = ("B-" if s == ent["start"] else "I-") + ent["label"]
                break
        tokens.append(m.group())
        tags.append(tag)
    return tokens, tags


def load_field_phrases():
    path = HERE / "field_phrases.jsonl"
    rows = []
    if path.exists():
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
            if line.strip():
                r = json.loads(line)
                r.setdefault("entities", [])
                r.setdefault("lang", "field")
                r["template_id"] = f"field-{i}"
                r["source"] = "field"
                rows.append(r)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-intent", type=int, default=200, help="target examples per intent")
    ap.add_argument("--test-template-share", type=float, default=0.2)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default=str(OUT), help="output folder (default: data/)")
    args = ap.parse_args()
    rng = random.Random(args.seed)

    splits = defaultdict(list)
    for intent in INTENTS:
        templates = list(enumerate(TEMPLATES[intent]))
        rng.shuffle(templates)
        n_test = max(2, round(len(templates) * args.test_template_share))
        # Hold out one template per language in turn, so every language is in the test set
        by_lang = defaultdict(list)
        for tid, (lang, _) in templates:
            by_lang[lang].append(tid)
        langs = sorted(by_lang, key=lambda l: rng.random())

        def hold_out(n):
            ids, i = set(), 0
            while len(ids) < n and i < 60:
                pool = by_lang[langs[i % len(langs)]]
                if len(pool) > 1:  # always leave at least one template of each language for training
                    ids.add(pool.pop())
                i += 1
            return ids

        test_ids = hold_out(n_test)
        # Validation also uses its own unseen templates, so model selection and
        # confidence calibration reflect new phrasings (not memorised ones).
        val_ids = hold_out(max(2, round(len(templates) * 0.15)))
        per_template = max(1, args.per_intent // len(templates))
        for tid, (lang, tpl) in templates:
            seen = set()
            attempts = 0
            while len(seen) < per_template and attempts < per_template * 15:
                attempts += 1
                text, ents = fill(tpl, lang, rng)
                text, ents = augment(text, ents, lang, rng)
                if text in seen:
                    continue
                seen.add(text)
                tokens, bio = to_bio(text, ents)
                ex = {"text": text, "intent": intent, "lang": lang, "template_id": f"{intent}-{tid}",
                      "source": "template", "entities": ents, "tokens": tokens, "bio": bio}
                if tid in test_ids:
                    splits["test"].append(ex)
                elif tid in val_ids:
                    splits["val"].append(ex)
                else:
                    splits["train"].append(ex)

    for ex in load_field_phrases():
        ex["tokens"], ex["bio"] = to_bio(ex["text"], ex["entities"])
        splits[ex.pop("split", "train")].append(ex)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    # Never let the same sentence appear in two splits
    seen_text = set()
    for name in ("test", "val", "train"):
        unique = []
        for ex in splits[name]:
            key = ex["text"].lower().strip(" ?؟")
            if key not in seen_text:
                seen_text.add(key)
                unique.append(ex)
        rng.shuffle(unique)
        for i, ex in enumerate(unique):
            ex["id"] = f"{name}-{i:05d}"
        splits[name] = unique
        with open(out / f"{name}.jsonl", "w", encoding="utf-8") as f:
            for ex in unique:
                f.write(json.dumps({"id": ex["id"], **{k: v for k, v in ex.items() if k != "id"}}, ensure_ascii=False) + "\n")

    bio_labels = ["O"] + [f"{p}-{l}" for l in ENTITY_LABELS for p in ("B", "I")]
    (out / "labels.json").write_text(json.dumps({"intents": INTENTS, "entity_labels": ENTITY_LABELS, "bio_labels": bio_labels},
                                                ensure_ascii=False, indent=2), encoding="utf-8")
    stats = {name: {"total": len(rows),
                    "by_intent": dict(Counter(r["intent"] for r in rows)),
                    "by_lang": dict(Counter(r["lang"] for r in rows))}
             for name, rows in splits.items()}
    (out / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    for name in ("train", "val", "test"):
        print(f"{name:5s} {stats[name]['total']:5d}  {stats[name]['by_lang']}")


if __name__ == "__main__":
    main()
