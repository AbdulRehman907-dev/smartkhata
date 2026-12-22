"""Whisper sizes compared for Smart Khata's own speech recognition (22 Dec 2026).

Two kinds of test:

1. Real read speech, Google FLEURS test sets (Urdu ur_pk; Punjabi pa_in in Gurmukhi script):
   word error rate (WER), character error rate (CER) and speed on this computer's CPU.

       py -3.13 ml/speech/whisper_compare.py fleurs --data <folder> --lang ur --n 100

   <folder> holds test.tsv and wav/... as unpacked from huggingface.co/datasets/google/fleurs.

2. Shop commands recorded by people (the test that matters): each recording is transcribed and the text is given to
   the app's own cart reader (POST /api/ai/cart, in-memory shop); a command counts as right when the product and
   quantity added are the ones the typed command gives.

       py -3.13 ml/speech/whisper_compare.py commands --data <folder>

   <folder> holds the audio files and labels.jsonl: {"file": "01.m4a", "text": "do kilo cheeni"} per line.
   With --prompt the shop's product names are given to Whisper as words to expect.

Models: tiny, base, small (faster-whisper, int8 on CPU). Nothing here is used by the app yet.
"""
import argparse
import asyncio
import csv
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1]
MODELS = ("tiny", "base", "small")

# Urdu / Punjabi text made comparable: letter forms evened out, vowel marks and punctuation dropped
_FORMS = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ه": "ہ", "ۀ": "ہ", "ة": "ہ", "أ": "ا", "إ": "ا", "آ": "ا",
                        "ۓ": "ے", "ئ": "ی", "ؤ": "و", "ھ": "ھ"})


def norm(text: str) -> str:
    t = unicodedata.normalize("NFC", text).lower().translate(_FORMS)
    t = "".join(ch for ch in t if unicodedata.category(ch) not in ("Mn", "Cf"))
    t = re.sub(r"[^\w\s]", " ", t)
    return " ".join(t.split())


def edits(a, b) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def load_model(size: str):
    from faster_whisper import WhisperModel
    return WhisperModel(size, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)


def transcribe(model, path, lang, prompt=None):
    segments, info = model.transcribe(str(path), language=lang, beam_size=5, vad_filter=False,
                                      initial_prompt=prompt, condition_on_previous_text=False)
    return " ".join(s.text.strip() for s in segments), info.duration


def fleurs(args):
    data = Path(args.data)
    rows = []
    with open(data / "test.tsv", encoding="utf-8") as f:
        for r in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            rows.append((r[1], r[2]))  # file name, transcription
    wavs = {p.name: p for p in Path(args.wav or data / "wav").rglob("*.wav")}
    rows = [(wavs[n], t) for n, t in rows if n in wavs]
    seen, picked = set(), []
    for p, t in rows:  # FLEURS repeats a sentence with several speakers: one recording per sentence
        if t not in seen:
            seen.add(t)
            picked.append((p, t))
    picked = picked[: args.n]
    print(f"FLEURS {args.lang}: {len(picked)} recordings")
    for size in args.models:
        t0 = time.time()
        model = load_model(size)
        load = time.time() - t0
        we = wn = ce = cn = 0
        audio = spent = 0.0
        shown = 0
        for p, ref in picked:
            t0 = time.time()
            hyp, dur = transcribe(model, p, args.lang)
            spent += time.time() - t0
            audio += dur
            r, h = norm(ref), norm(hyp)
            we += edits(r.split(), h.split())
            wn += len(r.split())
            ce += edits(r.replace(" ", ""), h.replace(" ", ""))
            cn += len(r.replace(" ", ""))
            if shown < args.show:
                print(f"    ref: {ref[:90]}\n    {size:5}: {hyp[:90]}")
                shown += 1
        print(f"  {size:5}  WER {100 * we / wn:5.1f}%   CER {100 * ce / cn:5.1f}%   "
              f"{spent / audio:4.2f} s per s of speech   load {load:4.1f} s")


async def commands(args):
    sys.path.insert(0, str(BACKEND))
    os.chdir(BACKEND)
    from httpx import ASGITransport, AsyncClient
    from app.database import set_mock_db
    set_mock_db(True)
    from app.main import app
    sys.path.insert(0, str(BACKEND / "ml" / "intent_dataset"))
    from product_match_eval import CATALOGUE

    data = Path(args.data)
    labels = [json.loads(line) for line in open(data / "labels.jsonl", encoding="utf-8") if line.strip()]
    prompt = ", ".join(n for name, urdu, _, others in CATALOGUE for n in [name, urdu, *others])
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        r = await client.post("/api/auth/register", json={"username": "stt_eval", "password": "password123", "name": "E"})
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        for name, urdu, unit, others in CATALOGUE:
            await client.post("/api/products", json={"name": name, "urdu_name": urdu, "category": "G", "unit": unit,
                                                     "buying_price": 80, "selling_price": 100, "current_stock": 500,
                                                     "aliases": others}, headers=h)

        async def cart(text):
            res = (await client.post("/api/ai/cart", json={"text": text, "cart": []}, headers=h)).json()
            return sorted((line["product_name"], line["quantity"]) for line in res.get("cart", [])) if res.get("ok") else None

        truth = [await cart(row["text"]) for row in labels]
        print(f"{len(labels)} recorded commands; the typed text is understood for {sum(t is not None for t in truth)}")
        for size in args.models:
            model = load_model(size)
            for lang in args.langs:
                for use_prompt in ((False, True) if args.prompt else (False,)):
                    right = 0
                    spent = audio = 0.0
                    for row, want in zip(labels, truth):
                        t0 = time.time()
                        hyp, dur = transcribe(model, data / row["file"], lang, prompt if use_prompt else None)
                        spent += time.time() - t0
                        audio += dur
                        got = await cart(hyp)
                        ok = want is not None and got == want
                        right += ok
                        if args.show and not ok:
                            print(f"      {row['text']!r} heard {hyp!r}")
                    print(f"  {size:5} lang={lang} prompt={'yes' if use_prompt else 'no '}  "
                          f"command right {100 * right / len(labels):5.1f}%   {spent / max(audio, 1e-9):4.2f} s per s")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("test", choices=["fleurs", "commands"])
    ap.add_argument("--data", required=True)
    ap.add_argument("--wav", help="folder of the FLEURS wav files (default <data>/wav)")
    ap.add_argument("--lang", default="ur")
    ap.add_argument("--langs", nargs="+", default=["ur"])
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--show", type=int, default=0)
    ap.add_argument("--prompt", action="store_true")
    ap.add_argument("--models", nargs="+", default=list(MODELS))
    args = ap.parse_args()
    if args.test == "fleurs":
        fleurs(args)
    else:
        asyncio.run(commands(args))


if __name__ == "__main__":
    main()
