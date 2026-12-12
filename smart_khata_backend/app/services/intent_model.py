"""Trained intent classifier for voice commands (SRS FR-05 / FR-14).

The model is trained offline by ml/intent_dataset/train.py on the labelled
command dataset and saved to app/ml_models/intent_model.joblib. At run time it
returns the intent and a confidence score; commands below the 0.60 threshold
are asked to be repeated. Entity extraction (product, amount, customer...) is
done by the rule-based extractors in ai_service.py.

The same normalise() is used for training and prediction.
"""
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Optional, Tuple

MODEL_DIR = Path(__file__).resolve().parents[1] / "ml_models"
MODEL_PATH = MODEL_DIR / "intent_model.joblib"
META_PATH = MODEL_DIR / "intent_model.json"
CONFIDENCE_THRESHOLD = 0.60

# Roman spellings of common Urdu-script words, appended to the text so that
# Urdu-script commands share features with the much larger Roman Urdu data.
_GLOSS = {
    "اسٹاک": "stock", "سٹاک": "stock", "کتنا": "kitna", "کتنی": "kitna", "کتنے": "kitna",
    "بچا": "bacha", "بچی": "bacha", "رہ": "reh", "موجود": "available", "پڑی": "para",
    "بیچو": "becho", "فروخت": "sale", "دے": "de", "دو": "do", "ادھار": "udhaar",
    "کھاتہ": "khata", "کھاتے": "khata", "کھاتا": "khata", "حساب": "hisaab", "بقایا": "baqaya",
    "بقایہ": "baqaya", "باقی": "baqi", "دیے": "diye", "دیا": "diya", "بھیجے": "bheje",
    "جمع": "jama", "وصول": "wasool", "روپے": "rupay", "خرچ": "kharch", "خرچہ": "kharcha",
    "خرچے": "kharcha", "بل": "bill", "کرایہ": "kiraya", "بجلی": "bijli", "ادا": "ada",
    "اضافہ": "izafa", "بڑھا": "barha", "ڈالو": "daalo", "شامل": "shamil", "مال": "maal",
    "آیا": "aaya", "حاضر": "present", "غیر": "ghair", "حاضری": "hazri", "لگاؤ": "lagao",
    "لگا": "laga", "چھٹی": "chutti", "سیل": "sale", "منافع": "munafa", "رپورٹ": "report",
    "تنخواہ": "tankhwah", "پرنٹ": "print", "رسید": "raseed", "بھیجو": "bhejo", "بھیج": "bhej",
    "پچھلا": "pichla", "آخری": "aakhri", "واٹس": "whatsapp", "میسج": "message", "یاد": "yaad",
    "دہانی": "dahani", "فون": "phone", "کال": "call", "ملاؤ": "milao", "نمبر": "number",
    "نوٹ": "note", "واپس": "wapas", "نیا": "naya", "نئی": "nayi", "کسٹمر": "customer",
    "گاہک": "gahak", "پروڈکٹ": "product", "آئٹم": "item", "قیمت": "qeemat", "ریٹ": "rate",
    "منگوانا": "mangwana", "منگواؤ": "mangwao", "کم": "kam", "ختم": "khatam", "سپلائر": "supplier",
    "آج": "aaj", "مہینے": "mahine", "ہفتے": "hafte", "ہے": "hai", "ہیں": "hain", "کا": "ka",
    "کی": "ki", "کے": "ke", "نے": "ne", "کو": "ko", "سے": "se", "میں": "mein", "کیا": "kya",
    "بتاؤ": "batao", "دکھاؤ": "dikhao", "چیک": "check", "کرو": "karo", "بناؤ": "banao",
    "لکھو": "likho", "پیسے": "paise", "کتنے": "kitne", "مجھے": "mujhe", "میری": "meri",
    "ملازم": "mulazim", "دن": "din", "ہوئی": "hui", "ہوا": "hua", "لیا": "liya", "دینے": "dene",
    "موسم": "mausam", "گانا": "gaana", "کون": "kaun", "کھولو": "kholo", "بنا": "bana",
}
# Punjabi, regional and English words for the same ideas, glossed to the word the
# training sentences use most (Dec 2026). Spoken numbers gloss to 0, like digits.
# "do" (two / give) is left out on purpose: it is also the commonest verb.
_GLOSS.update({
    # Roman Punjabi
    "kinna": "kitna", "kinni": "kitna", "kinne": "kitna", "vikri": "sale", "vich": "mein",
    "ditte": "diye", "dite": "diye", "dita": "diya", "ditta": "diya", "deyo": "do", "ajj": "aaj",
    "hor": "aur", "pao": "daalo", "mukk": "khatam", "mukan": "khatam", "mukkan": "khatam",
    "vekhao": "dikhao", "tankhah": "tankhwah", "nawa": "naya", "nawi": "nayi", "nawan": "naya", "navaan": "naya",
    "nawaan": "naya", "navan": "naya", "نواں": "naya", "نویں": "nayi", "kehdi": "kaunsi",
    "sunehra": "message", "pye": "para", "pare": "para", "pari": "para", "pya": "para",
    "vadha": "barha", "vech": "becho", "vecho": "becho", "kiddan": "kaise",
    # Roman Urdu spellings and synonyms
    "bhaao": "rate", "bhao": "rate", "bhav": "rate", "daam": "qeemat", "price": "qeemat",
    "kamaya": "munafa", "kamai": "munafa", "kamaai": "munafa", "kamayi": "munafa",
    "khareedari": "mangwana", "mangwani": "mangwana", "mangwane": "mangwana",
    "lautane": "wapas", "lotane": "wapas", "mor": "wapas", "baqaya": "baqi", "zimme": "baqi",
    "yaad": "reminder", "dilao": "reminder", "karwao": "karao", "salary": "tankhwah",
    # English
    "wages": "tankhwah", "ring": "call", "dial": "call", "remind": "reminder", "dues": "baqi",
    "owe": "baqi", "owes": "baqi", "outstanding": "baqi", "earned": "munafa", "earning": "munafa",
    "income": "munafa", "profit": "munafa", "restock": "mangwana", "reorder": "mangwana",
    "cost": "qeemat", "costs": "qeemat", "rate": "rate", "receipt": "raseed", "invoice": "bill",
    "rent": "kiraya", "electricity": "bijli", "spent": "kharch", "arrived": "aaya",
    "received": "wasool", "deposited": "jama", "low": "kam", "change": "wapas",
    # Urdu script
    "پڑا": "para", "پڑے": "para", "کمائی": "munafa", "منگوانی": "mangwana", "منگوانے": "mangwana",
    "پیغام": "message", "لوٹانے": "wapas", "چیز": "cheez", "چیزیں": "cheez", "سامان": "saman",
    "پیسوں": "paise", "بھاؤ": "rate", "رقم": "raqam", "کرایہ": "kiraya", "گیس": "gas",
    "حاضر": "present", "تنخواہ": "tankhwah", "کراؤ": "karao", "خریدے": "kharide",
    # spoken numbers
    **{w: "0" for w in (
        "ek aik teen chaar char paanch panch chay chhe saat aath nau das bees tees chalees pachaas "
        "sau so hazaar hazar lakh dhai dhaai dedh dirh sawa adha aadha "
        "one two three four five six seven eight nine ten twenty fifty hundred thousand "
        "ایک تین چار پانچ چھ سات آٹھ نو دس بیس تیس پچاس سو ہزار لاکھ ڈھائی ڈیڑھ سوا"
    ).split()},
})
_URDU_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_CHAR_FIX = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ۀ": "ہ", "ة": "ہ"})
_PUNCT = re.compile(r"[\?\!\.,؟،۔:;\"'()]+")


def normalise(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "").translate(_URDU_DIGITS).translate(_CHAR_FIX).lower()
    t = _PUNCT.sub(" ", t)
    t = re.sub(r"\d+", " 0 ", t)  # the exact number never decides the intent
    t = re.sub(r"\s+", " ", t).strip()
    glosses = [_GLOSS[w] for w in t.split() if w in _GLOSS]
    return f"{t} | {' '.join(glosses)}" if glosses else t


@lru_cache(maxsize=1)
def _load():
    import joblib
    if not MODEL_PATH.exists():
        raise RuntimeError(
            f"Intent model not found at {MODEL_PATH}. Train it with: py -3.13 ml/intent_dataset/train.py"
        )
    model = joblib.load(MODEL_PATH)
    meta = json.loads(META_PATH.read_text(encoding="utf-8")) if META_PATH.exists() else {}
    return model, meta


def predict_intent(text: str) -> Tuple[str, float]:
    """Returns (intent, confidence) for a transcribed command."""
    model, meta = _load()
    proba = model.predict_proba([normalise(text)])[0]
    temperature = float(meta.get("temperature", 1.0))
    if temperature != 1.0:
        import numpy as np
        logits = np.log(np.clip(proba, 1e-12, 1.0)) / temperature
        proba = np.exp(logits - logits.max())
        proba = proba / proba.sum()
    idx = int(proba.argmax())
    return str(model.classes_[idx]), float(proba[idx])


def model_info() -> Optional[dict]:
    try:
        return _load()[1]
    except Exception:
        return None
