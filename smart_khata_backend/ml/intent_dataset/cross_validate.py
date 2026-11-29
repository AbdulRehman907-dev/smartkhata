"""Repeated held-out-template evaluation (the number to report).

    py -3.13 ml/intent_dataset/cross_validate.py          # 5 random splits

One random split can be lucky or unlucky because whole sentence patterns are
held out. This script regenerates the dataset with 5 different seeds, trains
and scores each, and reports mean ± standard deviation. Results are saved to
data/cross_validation.json. The shipped model itself is trained by train.py.
"""
import json
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEEDS = [1, 2, 3, 4, 5]
runs = []
with tempfile.TemporaryDirectory() as tmp:
    for seed in SEEDS:
        out = Path(tmp) / f"seed{seed}"
        subprocess.run([sys.executable, str(HERE / "generate.py"), "--seed", str(seed), "--per-intent", "220",
                        "--out", str(out)], check=True, capture_output=True)
        res = subprocess.run([sys.executable, str(HERE / "train.py"), "--data", str(out), "--no-save"],
                             check=True, capture_output=True, text=True, encoding="utf-8")
        line = next(l for l in res.stdout.splitlines() if l.startswith("RESULT_JSON "))
        r = json.loads(line[len("RESULT_JSON "):])
        runs.append(r)
        print(f"seed {seed}: accuracy {r['accuracy']:.3f}  macro-F1 {r['macro_f1']:.3f}  "
              f"confident {r['share_above']:.1%} at {r['acc_above']:.3f}")


def ms(key, sub=None):
    vals = [r[key] if sub is None else r[key][sub] for r in runs if sub is None or sub in r[key]]
    return round(statistics.mean(vals), 4), round(statistics.stdev(vals), 4)


summary = {
    "splits": len(runs),
    "accuracy": ms("accuracy"),
    "macro_f1": ms("macro_f1"),
    "share_confident": ms("share_above"),
    "accuracy_when_confident": ms("acc_above"),
    "mistakes_caught_by_threshold": ms("caught"),
    "accuracy_by_language": {lang: ms("by_lang", lang) for lang in ["ur", "rur", "en", "pa", "mix"]},
    "runs": runs,
}
(HERE / "data" / "cross_validation.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
print(f"\nAccuracy {summary['accuracy'][0]:.3f} ± {summary['accuracy'][1]:.3f}   "
      f"Macro-F1 {summary['macro_f1'][0]:.3f} ± {summary['macro_f1'][1]:.3f}")
print(f"Confident (>= 0.60): {summary['share_confident'][0]:.1%} of commands, "
      f"accuracy {summary['accuracy_when_confident'][0]:.3f}; "
      f"mistakes caught by the threshold {summary['mistakes_caught_by_threshold'][0]:.1%}")
print("By language:", {k: f"{v[0]:.3f}±{v[1]:.3f}" for k, v in summary["accuracy_by_language"].items()})
