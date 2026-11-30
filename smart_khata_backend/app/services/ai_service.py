import os
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Optional, List, Tuple
from app.services.inventory_service import get_products, adjust_stock
from app.services.customer_service import get_customers, record_customer_payment
from app.services.employee_service import get_employees, mark_attendance
from app.services.cashbook_service import get_dashboard_metrics
from app.services.forecast_service import generate_demand_forecast
from app.services.order_service import create_order
from app.services.intent_model import predict_intent, CONFIDENCE_THRESHOLD
from app.models.schemas import (
    CustomerPayment, AttendanceMark, OrderCreate, OrderLineItem,
    ExpenseCreate
)

_whisper_model = None

# ---------------------------------------------------------------------------
# Urdu number word → digit mapping
# ---------------------------------------------------------------------------
_URDU_NUM_WORDS: Dict[str, float] = {
    # Fractions & Weights
    "aadha": 0.5, "adhaa": 0.5, "half": 0.5, "آدھا": 0.5, "ادھا": 0.5,
    "paao": 0.25, "paav": 0.25, "quarter": 0.25, "پاؤ": 0.25, "پاو": 0.25,
    "dhai": 2.5, "ڈھائی": 2.5, "ڈھائ": 2.5,
    "dedh": 1.5, "ڈیڑھ": 1.5,
    # 1 - 10
    "ek": 1, "aik": 1, "ایک": 1, "۱": 1,
    "do": 2, "دو": 2, "۲": 2,
    "teen": 3, "تین": 3, "۳": 3,
    "char": 4, "chaar": 4, "چار": 4, "۴": 4,
    "paanch": 5, "panj": 5, "پانچ": 5, "پنج": 5, "۵": 5,
    "chhe": 6, "che": 6, "چھ": 6, "۶": 6,
    "saat": 7, "سات": 7, "۷": 7,
    "aath": 8, "ath": 8, "آٹھ": 8, "اٹھ": 8, "۸": 8,
    "nau": 9, "no": 9, "نو": 9, "۹": 9,
    "das": 10, "دس": 10, "۱۰": 10,
    # 11 - 20
    "gyarah": 11, "گیارہ": 11, "۱۱": 11,
    "barah": 12, "بارہ": 12, "۱۲": 12,
    "terah": 13, "تیرہ": 13, "۱۳": 13,
    "chaudah": 14, "چودہ": 14, "۱۴": 14,
    "pandrah": 15, "pandreh": 15, "پندرہ": 15, "۱۵": 15,
    "solah": 16, "سولہ": 16, "۱۶": 16,
    "satrah": 17, "سترہ": 17, "۱۷": 17,
    "atharah": 18, "اٹھارہ": 18, "۱۸": 18,
    "unnees": 19, "unveeh": 19, "انیس": 19, "۱۹": 19,
    "bees": 20, "veeh": 20, "بیس": 20, "۲۰": 20,
    # Tens & Multiples
    "pachees": 25, "pachis": 25, "پچیس": 25,
    "tees": 30, "تیس": 30, "۳۰": 30,
    "paintees": 35, "پینتیس": 35,
    "chalis": 40, "چالیس": 40, "۴۰": 40,
    "paintalis": 45, "پینتالیس": 45,
    "pachas": 50, "panjah": 50, "پچاس": 50, "۵۰": 50,
    "saath": 60, "ساٹھ": 60, "۶۰": 60,
    "sattar": 70, "ستر": 70, "۷۰": 70,
    "assi": 80, "اسی": 80, "۸۰": 80,
    "nabbe": 90, "naway": 90, "نوے": 90, "۹۰": 90,
    "sau": 100, "so": 100, "سو": 100, "۱۰۰": 100,
    "dhai sau": 250, "ڈھائی سو": 250,
    "char sau": 400, "چار سو": 400,
    "pach sau": 500, "panj sau": 500, "پانچ سو": 500, "پنج سو": 500,
    "hazar": 1000, "ہزار": 1000, "۱۰۰۰": 1000,
    "do hazar": 2000, "دو ہزار": 2000,
    "teen hazar": 3000, "تین ہزار": 3000,
    "char hazar": 4000, "چار ہزار": 4000,
    "paanch hazar": 5000, "panj hazar": 5000, "پانچ ہزار": 5000,
    "das hazar": 10000, "دس ہزار": 10000,
    "pandreh hazar": 15000, "پندرہ ہزار": 15000,
    "bees hazar": 20000, "بیس ہزار": 20000,
    "pachas hazar": 50000, "پچاس ہزار": 50000,
    "lakh": 100000, "لاکھ": 100000, "ایک لاکھ": 100000,
    "do lakh": 200000, "دو لاکھ": 200000,
}

URDU_NAME_MAP = {
    "علی": ["ali", "muhammad ali"],
    "محمد": ["muhammad", "mohammad", "mohd"],
    "طارق": ["tariq", "tariq mahmood", "tariq mehmood"],
    "محمود": ["mahmood", "mehmood"],
    "بلال": ["bilal", "bilal helper", "bilal ahmad"],
    "اسلم": ["aslam", "chaudhry aslam"],
    "سجاد": ["sajjad", "sajjad khan"],
    "چودھری": ["chaudhry", "ch"],
    "حاجی": ["haji"],
    "حسن": ["hassan", "hasan"],
    "خان": ["khan"],
    "احمد": ["ahmad", "ahmed"],
    "عثمان": ["usman", "osman"],
    "حمزہ": ["hamza"],
    "عمر": ["umar", "omer"],
    "وقاص": ["waqas"],
    "رانا": ["rana"],
    "خالد": ["khalid"],
    "اسد": ["asad"],
    "فاروق": ["farooq"],
    "ناصر": ["nasir"],
    "راشد": ["rashid"],
}

_MULTIPLIERS = {"sau": 100, "so": 100, "سو": 100, "hazar": 1000, "hazaar": 1000, "ہزار": 1000,
                "lakh": 100000, "laakh": 100000, "لاکھ": 100000}
# Words that are also ordinary words ("de do" = give, "no", "so") count as numbers
# only when a multiplier follows (e.g. "do hazar").
_AMBIGUOUS = {"do", "no", "so", "che", "ath", "nau", "دو", "نو", "سو"}
_MODIFIERS = {"saarhe": 0.5, "sarhe": 0.5, "ساڑھے": 0.5, "sawa": 0.25, "سوا": 0.25, "pone": -0.25, "پونے": -0.25}


def _spoken_numbers(text: str) -> List[float]:
    """All amounts spoken in words or digits, e.g. 'ek hazar paanch sau' -> [1500.0]."""
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text.lower())  # "1,500" -> "1500"
    tokens = re.findall(r"\d+(?:\.\d+)?|[^\W\d_]+", t)
    values: List[float] = []
    total, current, in_run, pending = 0.0, 0.0, False, 0.0

    def close():
        nonlocal total, current, in_run, pending
        if in_run and (total + current) > 0:
            values.append(total + current)
        total, current, in_run, pending = 0.0, 0.0, False, 0.0

    for i, tok in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if tok in _MODIFIERS and (nxt in _URDU_NUM_WORDS or re.fullmatch(r"[\d.]+", nxt)):
            pending = _MODIFIERS[tok]
            continue
        if tok in _MULTIPLIERS and (tok != "so" or in_run) and (tok not in ("سو",) or in_run or True):
            if tok in ("so",) and not in_run:
                close()
                continue
            # "sawa sau" = 125, "pone hazar" = 750: a pending fraction applies to the multiplier
            value = ((current if current else 1.0) + pending) * _MULTIPLIERS[tok]
            pending = 0.0
            if _MULTIPLIERS[tok] >= 1000:
                total += value
                current = 0.0
            else:
                current = value
            in_run = True
            continue
        if re.fullmatch(r"\d+(?:\.\d+)?", tok):
            if in_run and current and not total:
                close()
            current += float(tok) + pending
            pending = 0.0
            in_run = True
            continue
        word_val = _URDU_NUM_WORDS.get(tok)
        if word_val is not None and " " not in tok:
            if tok in _AMBIGUOUS and nxt not in _MULTIPLIERS:
                close()
                continue
            current += float(word_val) + pending
            pending = 0.0
            in_run = True
            continue
        close()
    close()
    return values


_FILLER_WORDS = {
    # commands and verbs
    "add", "karo", "kardo", "kar", "do", "de", "dein", "dena", "shamil", "banao", "bana", "likho", "daalo", "dalo",
    "naya", "nayi", "new", "customer", "khata", "product", "item", "supplier", "dealer", "wholesaler",
    "ko", "ne", "ka", "ki", "ke", "se", "mein", "main", "par", "pe", "aur", "hai", "wala", "wali",
    "qeemat", "keemat", "price", "rate", "rupay", "rupees", "rupaye", "rs", "paise", "paisay",
    "number", "phone", "fone", "mobile", "diye", "diya", "dena", "ada", "bheje", "payment", "kilo", "kg", "litre",
    "نیا", "نئی", "کسٹمر", "گاہک", "کھاتہ", "پروڈکٹ", "آئٹم", "سپلائر", "ڈیلر", "شامل", "کرو", "کریں", "دو", "دے",
    "کو", "نے", "کا", "کی", "کے", "سے", "میں", "پر", "اور", "ہے", "قیمت", "روپے", "روپیہ", "پیسے", "نمبر", "فون",
    "دیے", "دیا", "ادا", "کلو", "لیٹر", "والا", "والی",
}


def _name_from_command(text: str) -> str:
    """The name in a command such as 'naya customer Bilal Ahmed add karo 0312...' -> 'Bilal Ahmed'."""
    t = re.sub(r"\b03\d{2}[-\s]?\d{7}\b", " ", text)
    words = re.findall(r"[\w\u0600-\u06FF]+", t)
    keep = []
    for w in words:
        lw = w.lower()
        if lw in _FILLER_WORDS or lw in _URDU_NUM_WORDS or lw in _MULTIPLIERS or re.fullmatch(r"[\d.]+", lw):
            continue
        keep.append(w)
    return " ".join(keep).strip()


def _best_name_match(text: str, records: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Record whose name best matches the words in the text (whole name first, then shared words)."""
    tl = text.lower()
    best, best_score = None, 0
    for r in records:
        name = (r.get("name") or "").lower()
        if not name:
            continue
        if re.search(rf"(?<![\w\u0600-\u06FF]){re.escape(name)}(?![\w\u0600-\u06FF])", tl):
            score = 100 + len(name)
        else:
            toks = [w for w in re.findall(r"[\w\u0600-\u06FF]+", name) if len(w) >= 3]
            score = sum(1 for w in toks if re.search(rf"(?<![\w\u0600-\u06FF]){re.escape(w)}(?![\w\u0600-\u06FF])", tl))
        if score > best_score:
            best, best_score = r, score
    return best


def _extract_amount(text: str) -> float:
    """Money amount in a command (digits or spoken Urdu numbers). 0 when none is spoken."""
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text.lower())  # "1,500" -> "1500"

    # 1. Explicit money pattern like "500 روپے", "500 rs", "500 rupay"
    money_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:rupay|rupees|rupaye|rs|روپے|روپیہ|روپیے)", t)
    if money_match:
        return float(money_match.group(1))

    # 2. Numbers in words or digits; the largest one of at least 10 is the amount
    nums = _spoken_numbers(t)
    big = [n for n in nums if n >= 10]
    if big:
        return max(big)
    return nums[0] if nums else 0.0

def _extract_quantity_from_segment(segment: str) -> float:
    """Extract quantity from a specific product clause, prioritizing unit-associated numbers."""
    s = re.sub(r"\b03\d{2}[-\s]?\d{7}\b", " ", segment.lower())  # a phone number is never a quantity
    if re.search(r"(?:\b|\s|^)(?:آدھا|ادھا|aadha|adhaa|half)(?:\b|\s|$)", s):
        return 0.5
    if re.search(r"(?:\b|\s|^)(?:پاؤ|پاو|paao|paav|quarter)(?:\b|\s|$)", s):
        return 0.25
    if re.search(r"(?:\b|\s|^)(?:bori|bag|بوری)(?:\b|\s|$)", s):
        nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", s)]
        return (nums[0] if nums else 1.0) * 50.0  # 1 bori = 50 kg

    # 1. Check for explicit unit pattern like "8 kilo", "اٹھ کلو", "8 kg", "2 litre"
    unit_match = _UNIT_QTY.search(s)
    if unit_match:
        qty_str = unit_match.group(1).strip()
        if qty_str in _URDU_NUM_WORDS:
            return _URDU_NUM_WORDS[qty_str]
        try:
            return float(qty_str)
        except ValueError:
            pass

    # 2. Digits that are NOT money amounts. (?![\d.]) stops the regex from backing off
    #    to "40" in "400 کی", which would slip past the money check.
    non_money_nums = re.findall(
        r"(\d+(?:\.\d+)?)(?![\d.])(?!\s*(?:rupay|rupees|rupaye|rs|روپے|روپیہ|روپیے|کی|کا|کے|دیے|دیا|ki|ka|ke)(?![\w؀-ۿ]))",
        s,
    )
    if non_money_nums:
        return float(non_money_nums[0])

    # 3. Urdu number words (<= 100). Words that are also verbs ("de do", "so") only count
    #    next to a unit, which step 1 already handled.
    for word, val in _URDU_NUM_WORDS.items():
        if val <= 100 and word not in _AMBIGUOUS:
            if re.search(rf"(?:\b|\s|^){re.escape(word)}(?:\b|\s|$)", s):
                if not re.search(rf"{re.escape(word)}\s*(?:rupay|rupees|rs|روپے|روپیہ)", s):
                    return val

    # Only money amounts are left ("400 کی چینی"): the quantity comes from the amount
    # and the price (see _rupee_worth), so default to one unit here.
    return 1.0


# "8 kilo", "اٹھ کلو", "2 litre": a number tied to a unit is always a quantity.
_NUM_WORD_ALT = "|".join(sorted((re.escape(w) for w, v in _URDU_NUM_WORDS.items() if " " not in w and v <= 100),
                                key=len, reverse=True))
_UNIT_QTY = re.compile(
    rf"(?<![\w\u0600-\u06FF])(\d+(?:\.\d+)?|{_NUM_WORD_ALT})\s*(?:kilo|kg|کلو|کیلو|litre|لیٹر|liter|گرام|gram|پیکٹ|packet|دانہ|piece|درجن|dozen)"
)
# "400 کی چینی", "400 rupay ki cheeni": goods worth a money amount.
_WORTH = re.compile(
    r"(\d+(?:\.\d+)?)(?![\d.])\s*(?:rupay|rupees|rupaye|rs|روپے|روپیہ|روپیے)?\s*(?:کی|کا|کے|ki|ka|ke)(?![\w؀-ۿ])"
)


def _rupee_worth(segment: str) -> float:
    """Money value in 'Rs. X worth of <product>' phrasing; 0 when a unit quantity is spoken."""
    s = segment.lower()
    if _UNIT_QTY.search(s):
        return 0.0
    m = _WORTH.search(s)
    return float(m.group(1)) if m else 0.0


def _fmt_qty(qty: float) -> str:
    return f"{round(qty, 2):g}"


def _match_single_product(segment: str, products: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Match product within a text snippet."""
    s = segment.lower()
    tokens = set(re.findall(r"[\w\u0600-\u06FF]+", s))
    for p in products:
        p_name = p.get("name", "").lower()
        p_urdu = (p.get("urdu_name") or "").lower()
        terms = [w.lower() for w in p_name.split() if len(w) >= 3]
        terms += [w.lower() for w in p_urdu.split() if len(w) >= 2]

        if "rice" in p_name or "چاول" in p_urdu: terms += ["chawal", "چاول", "basmati", "چول", "super"]
        if "wheat" in p_name or "flour" in p_name or "atta" in p_name or "آٹا" in p_urdu: terms += ["atta", "آٹا", "flour", "maida", "کنک", "chakki"]
        if "sugar" in p_name or "چینی" in p_urdu: terms += ["shakar", "cheeni", "چینی", "sugar", "کھنڈ", "gur", "گڑ"]
        if "oil" in p_name or "تیل" in p_urdu: terms += ["tel", "تیل", "oil", "cooking oil", "habib", "sufi", "meezan"]
        if "ghee" in p_name or "گھی" in p_urdu: terms += ["ghee", "گھی", "دیسی گھی", "گھیو", "banaspati", "ڈلدا", "dalda"]
        if "tea" in p_name or "patti" in p_name or "پتی" in p_urdu or "چائے" in p_urdu: terms += ["patti", "پتی", "chaye", "چائے", "tapal", "lipton", "danedar"]
        if "daal" in p_name or "lentil" in p_name or "دال" in p_urdu: terms += ["daal", "دال", "chana", "moong", "masoor", "mash"]
        if "milk" in p_name or "doodh" in p_name or "دودھ" in p_urdu: terms += ["doodh", "دودھ", "milk", "olpers", "milkpak"]
        if "soap" in p_name or "sabun" in p_name or "صابن" in p_urdu: terms += ["sabun", "صابن", "soap", "lux", "dettol", "lifebuoy", "safeguard"]

        if p_name in s or (p_urdu and p_urdu in s) or any(tok in tokens for tok in terms):
            return p
    return None


def _extract_multi_line_items(text: str, products: List[Dict[str, Any]]) -> List[Tuple[Dict[str, Any], float]]:
    """
    Extract multiple product line items from compound sentences.
    e.g. '2 kilo chawal aur 1 litre tel aur 3 kilo cheeni'
    """
    delimiters = [r"\baur\b", r"\band\b", r"\bte\b", r"\bor\b", "،", ",", "اور", "تے", r"\bplus\b", r"\bsath\b", "ساتھ"]
    pattern = "|".join(delimiters)
    segments = re.split(pattern, text, flags=re.IGNORECASE)

    line_items: List[Tuple[Dict[str, Any], float]] = []
    seen_ids = set()

    for seg in segments:
        seg = seg.strip()
        if not seg:
            continue
        p = _match_single_product(seg, products)
        if p and p["id"] not in seen_ids:
            qty = _extract_quantity_from_segment(seg)
            line_items.append((p, qty))
            seen_ids.add(p["id"])

    if not line_items:
        p = _match_single_product(text, products)
        if p:
            qty = _extract_quantity_from_segment(text)
            line_items.append((p, qty))

    return line_items


def transcribe_audio_file(audio_file_path: str) -> str:
    """ASR Pipeline: Whisper -> Google Speech -> Heuristics."""
    global _whisper_model
    try:
        import whisper  # type: ignore
        if _whisper_model is None:
            _whisper_model = whisper.load_model("tiny")
        res = _whisper_model.transcribe(audio_file_path)
        text = res.get("text", "").strip()
        if text and len(text) > 2:
            return text
    except Exception:
        pass

    try:
        import speech_recognition as sr  # type: ignore
        recognizer = sr.Recognizer()
        rec_google = getattr(recognizer, "recognize_google", None)
        if rec_google:
            with sr.AudioFile(audio_file_path) as source:
                audio_data = recognizer.record(source)
                for lang in ["ur-PK", "en-US"]:
                    try:
                        result = rec_google(audio_data, language=lang)
                        if result and len(str(result).strip()) > 2:
                            return str(result).strip()
                    except Exception:
                        pass
    except Exception:
        pass

    # Never invent a command: if no recogniser produced text, report the failure
    # so the user can repeat it or use the touch screen (SRS FR-14).
    raise RuntimeError("Speech could not be recognised. Please speak again or use the touch screen.")


def _matches_any(text: str, keywords: List[str]) -> bool:
    return any(k in text for k in keywords)


# ---------------------------------------------------------------------------
# Main Commercial-Grade Intent Classifier & Ledger Engine
# ---------------------------------------------------------------------------
# Intents an employee may use (SRS Table 4.16 / FR-05). Everything else is owner-only.
EMPLOYEE_INTENTS = {"check_stock", "check_price", "create_order", "mark_attendance", "calculate_change", "generate_bill", "unknown"}
# Intents that change stock, money, or staff records and must be confirmed first.
MUTATING_INTENTS = {"supplier_payment", "add_expense", "record_payment", "add_customer", "add_product",
                    "add_stock", "mark_attendance", "pay_salary", "create_order"}


_DIGIT_MULTIPLIERS = [
    # Speech-to-text writes "پانچ سو" as "5 سو" or even "5 س"; "5 hazar" likewise.
    (re.compile(r"(\d+(?:\.\d+)?)\s*(?:سو|س|sau|so)(?![^\W\d_])", re.IGNORECASE), 100),
    (re.compile(r"(\d+(?:\.\d+)?)\s*(?:ہزار|hazar|hazaar|hazār)(?![^\W\d_])", re.IGNORECASE), 1000),
]


def _expand_digit_multipliers(text: str) -> str:
    """'5 س کے چاول' -> '500 کے چاول'; '2 hazar' -> '2000'."""
    for pattern, mult in _DIGIT_MULTIPLIERS:
        text = pattern.sub(lambda m: f"{float(m.group(1)) * mult:g}", text)
    return text


# "Ali ka record / hisaab / statement do": show that customer's khata.
_STATEMENT_WORDS = ["ریکارڈ", "record", "statement", "اسٹیٹمنٹ", "سٹیٹمنٹ", "hisaab", "hisab", "حساب",
                    "کھاتہ دکھاؤ", "کھاتا دکھاؤ", "khata dikhao", "khata dikhaao", "تفصیل", "detail"]


async def classify_and_execute_intent(
    text: str,
    context: Optional[Dict[str, Any]] = None,
    user: Optional[Dict[str, Any]] = None,
    execute: bool = False,
    action_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Commercial-grade Multilingual Kiryana Voice NLP Engine with:
    - Multi-item compound sales & credit khata
    - Customer and supplier debt tracking
    - Real-time stock alerts & predictive restock
    - Cashbook expense & salary recording
    - Daily revenue & profit summaries
    - WhatsApp direct reminder link generation
    - Automatic Urdu Nastaliq / Roman Urdu / English entity resolution
    """
    raw_text = _expand_digit_multipliers(text.strip())
    text_lower = raw_text.lower()

    # Multi-turn conversation context handling
    if context and context.get("pending_intent"):
        pending = context["pending_intent"]
        if pending == "ASK_CUSTOMER_FOR_PAYMENT":
            raw_text = f"{raw_text} ne {context.get('amount', 500)} rupay diye"
        elif pending == "ASK_PRODUCT_FOR_SALE":
            raw_text = f"{context.get('customer', 'Ali')} ko {raw_text} becho"
        elif pending == "ASK_QUANTITY":
            raw_text = f"{context.get('customer', 'Ali')} ko {raw_text} {context.get('product', 'chawal')} becho"
        text_lower = raw_text.lower()

    # Fetch master records
    products = await get_products()
    customers = await get_customers()
    employees = await get_employees()

    # ── Match Customer (with disambiguation & phone matching) ─────────────
    matched_customer: Optional[Dict[str, Any]] = None
    candidate_customers: List[Dict[str, Any]] = []

    for c in customers:
        c_name = c.get("name", "").lower()
        c_phone = str(c.get("phone", "")).strip()
        tokens = [t for t in c_name.split() if len(t) >= 3]
        phone_suffix = c_phone[-4:] if len(c_phone) >= 4 else ""

        is_match = False
        if c_name and c_name in text_lower:
            is_match = True
        elif any(tok in text_lower for tok in tokens):
            is_match = True
        elif phone_suffix and phone_suffix in text_lower:
            is_match = True
        else:
            for urdu_key, eng_aliases in URDU_NAME_MAP.items():
                if urdu_key in text_lower and any(alias in c_name for alias in eng_aliases):
                    is_match = True
                    break
        
        if is_match:
            candidate_customers.append(c)

    if len(candidate_customers) == 1:
        matched_customer = candidate_customers[0]
    elif len(candidate_customers) > 1:
        # Prioritize full phone number or phone suffix match
        phone_matched = [c for c in candidate_customers if str(c.get("phone", "")) and str(c.get("phone", ""))[-4:] in text_lower]
        if phone_matched:
            matched_customer = phone_matched[0]
        else:
            candidate_customers.sort(key=lambda x: len(x.get("name", "")), reverse=True)
            exact_full = [c for c in candidate_customers if c.get("name", "").lower() in text_lower]
            matched_customer = exact_full[0] if exact_full else candidate_customers[0]

    # ── Match Employee ─────────────────────────────────────────────────────
    matched_employee: Optional[Dict[str, Any]] = None
    for e in employees:
        e_name = e.get("name", "").lower()
        tokens = [t for t in e_name.split() if len(t) >= 3]
        if e_name in text_lower or any(tok in text_lower for tok in tokens):
            matched_employee = e
            break
        for urdu_key, eng_aliases in URDU_NAME_MAP.items():
            if urdu_key in text_lower:
                if any(alias in e_name for alias in eng_aliases):
                    matched_employee = e
                    break
        if matched_employee:
            break

    # ── Match Multi-Product Line Items ─────────────────────────────────────
    multi_line_items = _extract_multi_line_items(raw_text, products)

    # ── Detect Payment Method ──────────────────────────────────────────────
    payment_method = "cash"
    if _matches_any(text_lower, ["jazzcash", "jazz cash", "جاز کیش"]):
        payment_method = "jazzcash"
    elif _matches_any(text_lower, ["easypaisa", "easy paisa", "ایزی پیسہ"]):
        payment_method = "easypaisa"
    elif _matches_any(text_lower, ["nayapay", "naya pay", "نیا پے"]):
        payment_method = "nayapay"
    elif _matches_any(text_lower, ["bank", "transfer", "online", "بینک", "راستہ", "raast"]):
        payment_method = "bank"

    amount = _extract_amount(raw_text)

    # ── Intent: trained classifier (SRS FR-05/FR-14); entities come from the
    #    rule-based extractors above (customer, products, amount, wallet). ──
    predicted, confidence = predict_intent(raw_text)
    low_confidence = confidence < CONFIDENCE_THRESHOLD
    if low_confidence:
        predicted = "unknown"
    # A named customer plus "record / hisaab / statement" is a khata lookup (read-only).
    wants_statement = bool(matched_customer) and _matches_any(text_lower, _STATEMENT_WORDS)
    if wants_statement and predicted in ("unknown", "check_balance"):
        predicted, low_confidence = "check_balance", False

    intent = "unknown"
    entities: Dict[str, Any] = {}
    reply = ""
    needs_confirmation = False
    confirm_message = None
    whatsapp_url = None
    phone_url = None
    follow_up_prompt = None

    # ──────────────────────────────────────────────────────────────────────
    # 1. WHATSAPP_REMINDER (WhatsApp / SMS Khata Share)
    # ──────────────────────────────────────────────────────────────────────
    if predicted == "whatsapp_reminder":
        intent = "whatsapp_reminder"
        if matched_customer:
            bal = matched_customer.get("balance_due", 0)
            phone = matched_customer.get("phone", "03001234567")
            phone_clean = re.sub(r"\D", "", phone)
            if phone_clean.startswith("0"):
                phone_clean = "92" + phone_clean[1:]

            msg_text = (
                f"*احمد جنرل سٹور / Ahmad General Store*\n"
                f"محترم {matched_customer['name']} صاحب،\n"
                f"آپ کے کھاتے کا موجودہ بقایہ: *Rs. {bal:.0f}*\n"
                f"برائے مہربانی بقایا رقم کی جلد ادائیگی فرما کر شکریہ کا موقع دیں۔\n"
                f"_Smart Khata AI سسٹم_"
            )
            encoded_msg = urllib.parse.quote(msg_text)
            whatsapp_url = f"https://wa.me/{phone_clean}?text={encoded_msg}"

            entities = {
                "person": matched_customer["name"],
                "phone": phone,
                "balance": bal,
                "whatsapp_url": whatsapp_url,
            }
            reply = (
                f"📱 {matched_customer['name']} (بقایہ: Rs. {bal:.0f}) کا واٹس ایپ بل تیار ہے۔ "
                "بھیجنے کے لیے نیچے دیے گئے بٹن پر ٹیپ کریں۔"
            )
        else:
            reply = "کسٹمر کا نام بتائیں جسے واٹس ایپ پر بقایہ کا میسج بھیجنا ہے۔"

    # ──────────────────────────────────────────────────────────────────────
    # 2. CALL_CUSTOMER (Direct Voice Customer Call Action)
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "call_customer":
        intent = "call_customer"
        if matched_customer:
            phone = str(matched_customer.get("phone", "")).strip()
            phone_clean = re.sub(r"\D", "", phone)
            phone_url = f"tel:{phone_clean}"
            entities = {"person": matched_customer["name"], "phone": phone, "phone_url": phone_url}
            reply = f"📞 {matched_customer['name']} ({phone}) کو کال ملانے کے لیے نیچے ٹیپ کریں۔"
        else:
            reply = "کسٹمر کا نام بولیں جسے فون کرنا ہے۔ (مثال: 'Ali ko phone karo')"

    # ──────────────────────────────────────────────────────────────────────
    # 3. DAILY_SUMMARY (Today's Sales, Revenue, Cash & Profit Report)
    # MUST be checked before RECORD_SALE to avoid 'sale' keyword collision
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "run_report":
        intent = "run_report"
        try:
            metrics = await get_dashboard_metrics()
            rev = metrics.get("today_revenue", 0.0)
            prof = metrics.get("today_profit", 0.0)
            orders = metrics.get("order_count", 0)
            cash = metrics.get("cash_collected", 0.0)
            khata_pending = metrics.get("pending_khata_total", 0.0)

            entities = {
                "today_revenue": rev,
                "today_profit": prof,
                "order_count": orders,
                "cash_collected": cash,
                "pending_khata_total": khata_pending,
            }
            reply = (
                f"📊 آج کا کاروباری خلاصہ:\n"
                f"• کل فروخت: Rs. {rev:.0f} (آرڈرز: {orders})\n"
                f"• تخمینی منافع: Rs. {prof:.0f}\n"
                f"• کیش وصولی: Rs. {cash:.0f}\n"
                f"• مارکیٹ میں بقایہ: Rs. {khata_pending:.0f}"
            )
        except Exception as ex:
            reply = f"⚠️ رپورٹ دستیاب نہیں: {str(ex)}"

    # ──────────────────────────────────────────────────────────────────────
    # 4. SUPPLIER_PAYMENT (Vendor & Wholesaler Outgoing Payments)
    # MUST be checked before RECORD_PAYMENT to avoid 'diye' keyword collision
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "supplier_payment":
        intent = "supplier_payment"
        from app.services.inventory_service import get_suppliers, pay_supplier
        from app.models.schemas import SupplierPaymentCreate
        supplier = _best_name_match(raw_text, await get_suppliers())
        supplier_name = supplier["name"] if supplier else _name_from_command(raw_text)
        owed = float((supplier or {}).get("balance_owed") or 0)
        entities = {"supplier": supplier_name, "supplier_id": (supplier or {}).get("id"),
                    "amount": amount, "payment_method": payment_method}
        if not supplier:
            reply = (f"⚠️ سپلائر '{supplier_name}' نہیں ملا۔ پہلے Suppliers میں شامل کریں یا نام دوبارہ بولیں۔"
                     if supplier_name else "⚠️ کس سپلائر کو ادائیگی کرنی ہے؟ (Which supplier?)")
        elif amount <= 0:
            follow_up_prompt = "ASK_AMOUNT"
            reply = f"{supplier_name} کو کتنے پیسے دینے ہیں؟ (بقایا: Rs. {owed:.0f})"
        elif amount > owed:
            reply = f"⚠️ {supplier_name} کا بقایا صرف Rs. {owed:.0f} ہے، Rs. {amount:.0f} ادا نہیں ہو سکتے۔"
        else:
            needs_confirmation = True
            confirm_message = f"سپلائر '{supplier_name}' کو Rs. {amount:.0f} ({payment_method.upper()}) ادا کریں؟ (بقایا: Rs. {owed:.0f})"
            if not execute:
                reply = f"{confirm_message} (تصدیق کے لیے ہاں دبائیں)"
            else:
                res = await pay_supplier(supplier["id"], SupplierPaymentCreate(
                    amount=amount, wallet=payment_method, note="Voice AI",
                    client_id=f"voice_{action_id}" if action_id else None))
                reply = f"✅ سپلائر '{supplier_name}' کو Rs. {amount:.0f} ادا ہو گئے۔ نیا بقایا: Rs. {float(res.get('new_balance_owed') or 0):.0f}"

    # ──────────────────────────────────────────────────────────────────────
    # 5. ADD_EXPENSE (Utility Bills, Rent, Tea, Petrol, Store Maintenance)
    # MUST be checked before RECORD_PAYMENT to avoid 'diya'/'bil' overlaps
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "add_expense":
        intent = "add_expense"
        category = "misc"
        if _matches_any(text_lower, ["bijli", "electricity", "utility", "بجلی"]):
            category = "utilities"
        elif _matches_any(text_lower, ["rent", "kiraya", "کرایہ"]):
            category = "rent"
        elif _matches_any(text_lower, ["chai", "petrol", "maintenance", "مرمت"]):
            category = "operations"

        entities = {"amount": amount, "category": category, "payment_method": payment_method}
        needs_confirmation = amount > 0
        confirm_message = f"Rs. {amount:.0f} کا خرچ '{category.upper()}' میں ریکارڈ کریں؟"

        if amount > 0:
            if not execute:
                reply = f"{confirm_message} (تصدیق کے لیے ہاں دبائیں)"
            else:
                try:
                    from app.services.cashbook_service import create_expense
                    await create_expense(ExpenseCreate(
                        category=category,
                        amount=amount,
                        payment_method=payment_method,
                        note=f"Voice AI: {raw_text}"
                    ))
                    reply = f"✅ Rs. {amount:.0f} کا خرچ '{category.upper()}' میں کامیابی سے درج کیا گیا۔"
                except Exception as ex:
                    reply = f"⚠️ خرچ ریکارڈ نہیں ہو سکا: {str(ex)}"
        else:
            reply = "براہ کرم خرچ کی رقم بتائیں۔"

    # ──────────────────────────────────────────────────────────────────────
    # 6. CALCULATE_CHANGE (Cash Register Return Change Assistant)
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "calculate_change":
        intent = "calculate_change"
        all_nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", raw_text)]
        if len(all_nums) >= 2:
            note_val = max(all_nums[0], all_nums[1])
            bill_val = min(all_nums[0], all_nums[1])
            diff = max(0.0, note_val - bill_val)
            entities = {"tendered": note_val, "bill": bill_val, "change": diff}
            reply = f"💵 کسٹمر کو Rs. {diff:.0f} بقایا واپس کریں۔ (نوٹ: Rs. {note_val:.0f} - بل: Rs. {bill_val:.0f})"
        else:
            reply = "نوٹ اور بل کی رقم بولیں (مثال: '1000 کا نوٹ دیا اور 350 کا بل بنا')"

    # ──────────────────────────────────────────────────────────────────────
    # 7. RECORD_PAYMENT (Customer Khata Payment Received / Deposited)
    # MUST be checked BEFORE CUSTOMER_BALANCE so that "Ali ke khate mein 600 jamah karo" is recorded!
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "record_payment":
        intent = "record_payment"
        cust_name = matched_customer["name"] if matched_customer else "Customer"
        entities = {"person": cust_name, "amount": amount, "payment_method": payment_method}

        if matched_customer and amount <= 0:
            follow_up_prompt = "ASK_AMOUNT"
            reply = f"{matched_customer['name']} نے کتنے پیسے دیے؟ (How much did {matched_customer['name']} pay?)"
        elif matched_customer:
            needs_confirmation = True
            confirm_message = f"{matched_customer['name']} سے Rs. {amount:.0f} کی ادائیگی ({payment_method.upper()}) ریکارڈ کریں؟"
            if not execute:
                reply = f"{confirm_message} (تصدیق کے لیے ہاں دبائیں)"
            else:
                try:
                    payment_res = await record_customer_payment(CustomerPayment(
                        customer_id=matched_customer["id"],
                        amount=amount,
                        payment_method=payment_method,
                        note=f"Voice AI: {raw_text}"
                    ))
                    new_bal = payment_res.get("new_balance_due", 0)
                    reply = (
                        f"✅ Rs. {amount:.0f} کی ادائیگی {matched_customer['name']} کے لیے "
                        f"{payment_method.upper()} سے ریکارڈ کی گئی۔ "
                        f"نیا بقایہ: Rs. {new_bal:.0f}۔"
                    )
                except Exception as ex:
                    reply = f"⚠️ ادائیگی ریکارڈ نہیں ہو سکی: {str(ex)}"
        else:
            entities["customer_found"] = False
            reply = (
                f"⚠️ سسٹم میں اس نام کا کوئی کسٹمر نہیں ملا۔ "
                f"Rs. {amount:.0f} کی وصولی درج کرنے کے لیے پہلے نیا کسٹمر شامل کریں یا صحیح رجسٹرڈ نام بولیں۔"
            )

    # ──────────────────────────────────────────────────────────────────────
    # 8. CUSTOMER_BALANCE (Outstanding Khata Lookups)
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "check_balance":
        intent = "check_balance"
        if matched_customer:
            bal = matched_customer.get("balance_due", 0)
            entities = {"person": matched_customer["name"], "balance": bal}
            reply = f"{matched_customer['name']} کا کل بقایہ Rs. {bal:.0f} ہے۔"
            if wants_statement:
                from app.services.customer_service import get_customer_statement
                month = datetime.now(timezone(timedelta(hours=5))).strftime("%Y-%m")
                st = await get_customer_statement(matched_customer["id"], month)
                t = st["totals"]
                entities.update({"customer_id": matched_customer["id"], "statement_month": month})
                reply += (f" اس مہینے: خریداری Rs. {t['purchases']:.0f}، ادھار Rs. {t['debit']:.0f}، "
                          f"وصولی Rs. {t['payments']:.0f}۔ ({st['month_label']}: purchases Rs. {t['purchases']:.0f}, "
                          f"on credit Rs. {t['debit']:.0f}, paid Rs. {t['payments']:.0f})")
        else:
            # A negative balance is an advance the shop owes back (UC-04), not negative
            # udhaar, so it is reported separately (same rule as the dashboard).
            total = sum(max(0.0, c.get("balance_due", 0.0)) for c in customers)
            advance = sum(max(0.0, -c.get("balance_due", 0.0)) for c in customers)
            entities = {"total_pending": total, "total_advance": advance}
            reply = f"تمام کسٹمرز کا مجموعی بقایہ Rs. {total:.0f} ہے۔"
            if advance > 0:
                reply += f" (ایڈوانس جمع: Rs. {advance:.0f})"

    # ──────────────────────────────────────────────────────────────────────
    # 9. ADD_CUSTOMER (Voice Customer Onboarding)
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "add_customer":
        intent = "add_customer"
        from app.services.customer_service import create_customer
        from app.models.schemas import CustomerCreate

        phone_match = re.search(r"\b(03\d{9}|03\d{2}[-\s]?\d{7})\b", raw_text)
        phone = phone_match.group(0).replace(" ", "").replace("-", "") if phone_match else ""
        clean_name = _name_from_command(raw_text)

        entities = {"name": clean_name, "phone": phone}
        needs_confirmation = len(clean_name) >= 2
        phone_label = phone or "نمبر نہیں"
        confirm_message = f"نیا کسٹمر '{clean_name}' (فون: {phone_label}) شامل کریں؟"
        if not needs_confirmation:
            follow_up_prompt = "ASK_NAME"
            reply = "نئے کسٹمر کا نام کیا ہے؟ (What is the customer's name?)"
        elif not execute:
            reply = f"{confirm_message} (تصدیق کے لیے ہاں دبائیں)"
        else:
            try:
                new_cust = await create_customer(CustomerCreate(
                    name=clean_name,
                    phone=phone,
                    address="Local Market",
                    type="regular",
                    opening_balance=0.0
                ))
                entities = {"customer_id": new_cust["id"], "name": clean_name, "phone": phone}
                reply = f"✅ نیا کسٹمر '{clean_name}' (فون: {phone_label}) کامیابی سے شامل ہو گیا۔"
            except Exception as ex:
                reply = f"⚠️ کسٹمر شامل نہیں ہو سکا: {str(ex)}"

    # ──────────────────────────────────────────────────────────────────────
    # 11. ADD_PRODUCT (Voice Catalog Addition)
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "add_product":
        intent = "add_product"
        from app.services.inventory_service import create_product
        from app.models.schemas import ProductCreate

        name_clean = _name_from_command(raw_text) or "New Kiryana Item"

        price = amount if amount >= 10 else 100.0
        unit = "litre" if "litre" in text_lower or "لیٹر" in text_lower else "kg"
        
        needs_confirmation = True
        entities = {"product": name_clean, "price": price, "unit": unit}
        confirm_message = f"نیا پروڈکٹ '{name_clean}' (قیمت: Rs. {price:.0f}/{unit}) اسٹور میں شامل کریں؟"
        if not execute:
            reply = f"{confirm_message} (تصدیق کے لیے ہاں دبائیں)"
        else:
            try:
                new_prod = await create_product(ProductCreate(
                    name=name_clean,
                    urdu_name=name_clean,
                    category="General",
                    unit=unit,
                    buying_price=price * 0.85,
                    selling_price=price,
                    current_stock=0.0,  # stock is added when the delivery arrives
                    low_stock_threshold=5.0
                ))
                reply = f"✅ نیا پروڈکٹ '{name_clean}' (قیمت: Rs. {price:.0f}/{unit}) شامل کر دیا گیا۔"
                entities = {"product": name_clean, "price": price, "unit": unit}
            except Exception as ex:
                reply = f"⚠️ پروڈکٹ شامل نہیں ہو سکا: {str(ex)}"

    # ──────────────────────────────────────────────────────────────────────
    # 12. RESTOCK_LIST (Predictive AI Low Stock / Reorder Suggestions)
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "restock_list":
        intent = "restock_list"
        try:
            forecast_data = await generate_demand_forecast()
            raw_items = forecast_data.get("forecast_items") or forecast_data.get("forecasts") or []
            items = [i for i in raw_items if i.get("needs_restock")]
            if items:
                names = "، ".join(
                    f"{i['product_name']} ({i.get('suggested_reorder_qty', 10):.0f} {i.get('unit', 'qty')})"
                    for i in items
                )
                reply = f"دوبارہ منگوائیں: {names}۔"
            else:
                reply = "تمام پروڈکٹس کا اسٹاک کافی ہے!"
        except Exception as ex:
            reply = f"⚠️ فورکاسٹ دستیاب نہیں: {str(ex)}"

    # ──────────────────────────────────────────────────────────────────────
    # 12. CHECK_PRICE (Product Selling Price / Rate Inquiry)
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "check_price":
        intent = "check_price"
        if multi_line_items:
            price_reports = []
            for prod, _ in multi_line_items:
                sp = prod.get("selling_price", 0.0)
                unit = prod.get("unit", "kg")
                price_reports.append(f"{prod['name']} کا ریٹ Rs. {sp:.0f} فی {unit} ہے۔")
            entities = {
                "products": [p[0]["name"] for p in multi_line_items],
                "prices": [p[0].get("selling_price", 0.0) for p in multi_line_items]
            }
            reply = "\n".join(price_reports)
        else:
            reply = "براہ کرم پروڈکٹ کا نام بتائیں جس کا ریٹ معلوم کرنا ہے۔ (مثال: 'chawal ka rate kya hai')"

    # ──────────────────────────────────────────────────────────────────────
    # 13. ADD_STOCK (Stock Inwards / Inventory Addition)
    # MUST be checked before CHECK_STOCK to avoid 'stock' keyword collision
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "add_stock":
        intent = "add_stock"
        if multi_line_items:
            needs_confirmation = True
            confirm_message = "اسٹاک میں اضافہ کریں؟ " + ", ".join(
                f"{p['name']}: +{q:.1f} {p.get('unit', '')}" for p, q in multi_line_items
            )
        if multi_line_items and not execute:
            entities = {"items": [f"{p['name']}: +{q:.1f}" for p, q in multi_line_items]}
            reply = f"{confirm_message} (تصدیق کے لیے ہاں دبائیں)"
        elif multi_line_items:
            added_reports = []
            for prod, qty in multi_line_items:
                try:
                    updated = await adjust_stock(
                        prod["id"], qty,
                        reason=f"Voice AI stock addition: {raw_text}"
                    )
                    new_stk = updated.get("current_stock", prod.get("current_stock", 0) + qty)
                    added_reports.append(f"{prod['name']}: +{qty:.1f} {prod['unit']} (نیا اسٹاک: {new_stk:.1f})")
                except Exception:
                    pass
            entities = {"items": added_reports}
            reply = f"✅ اسٹاک میں اضافہ:\n" + "\n".join(added_reports)
        else:
            reply = "براہ کرم پروڈکٹ کا نام اور مقدار بتائیں تاکہ اسٹاک میں اضافہ ہو سکے۔"

    # ──────────────────────────────────────────────────────────────────────
    # 14. CHECK_STOCK (Inventory Stock Quantity & Low-Stock Alerts)
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "check_stock":
        intent = "check_stock"
        if multi_line_items:
            stock_reports = []
            for prod, _ in multi_line_items:
                stk = prod.get("current_stock", 0)
                unit = prod.get("unit", "unit")
                threshold = prod.get("low_stock_threshold", 5)
                status = "⚠️ کم اسٹاک" if stk <= threshold else "✅ کافی اسٹاک"
                stock_reports.append(f"{prod['name']}: {stk:.1f} {unit} ({status})")
            entities = {"products": [p[0]["name"] for p in multi_line_items]}
            reply = "\n".join(stock_reports)
        else:
            low = [p for p in products if p.get("current_stock", 0) <= p.get("low_stock_threshold", 5)]
            entities = {"total_products": len(products), "low_stock_count": len(low)}
            reply = f"کل {len(products)} پروڈکٹس۔ {len(low)} پروڈکٹس کا اسٹاک کم ہے۔"

    # ──────────────────────────────────────────────────────────────────────
    # 15. MARK_ATTENDANCE (Employee Attendance)
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "mark_attendance":
        intent = "mark_attendance"
        self_ref = _matches_any(text_lower, ["mujhe", "meri", "main", "mera", "مجھے", "میری", "میں"])
        emp_to_mark = matched_employee
        if not emp_to_mark and user and user.get("role") == "employee" and user.get("employee_id"):
            emp_to_mark = next((e for e in employees if e.get("id") == user["employee_id"]), None)
        if not emp_to_mark and self_ref is False and len(employees) == 1:
            emp_to_mark = employees[0]
        if emp_to_mark:
            status = (
                "absent"
                if _matches_any(text_lower, ["absent", "ghair", "nahi aya", "غیر حاضر", "چھٹی"])
                else "present"
            )
            entities = {"person": emp_to_mark["name"], "status": status, "employee_id": emp_to_mark.get("id")}
            today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            needs_confirmation = True
            confirm_message = f"{emp_to_mark['name']} کی آج کی حاضری '{status.upper()}' درج کریں؟"
            if not execute:
                reply = f"{confirm_message} (تصدیق کے لیے ہاں دبائیں)"
            else:
                try:
                    await mark_attendance(AttendanceMark(
                        employee_id=emp_to_mark["id"],
                        date=today_str,
                        status=status
                    ), actor=user)
                    reply = f"✅ {emp_to_mark['name']} کی حاضری آج '{status.upper()}' درج کی گئی۔"
                except Exception as ex:
                    reply = f"⚠️ حاضری ناکام: {str(ex)}"
        else:
            reply = "ملازم کا نام بتائیں جس کی حاضری لگانی ہے۔"

    # ──────────────────────────────────────────────────────────────────────
    # 16. PAY_SALARY (Staff Wages / Salaries)
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "pay_salary":
        intent = "pay_salary"
        target = matched_employee["name"] if matched_employee else ""
        entities = {"person": target, "amount": amount, "payment_method": payment_method}
        needs_confirmation = bool(matched_employee) and amount > 0
        confirm_message = f"{target} کو Rs. {amount:.0f} تنخواہ ({payment_method.upper()}) ادا کریں؟"
        if not matched_employee:
            reply = "⚠️ کس ملازم کو تنخواہ دینی ہے؟ (Which employee?)"
        elif amount <= 0:
            follow_up_prompt = "ASK_AMOUNT"
            reply = f"{target} کو کتنی تنخواہ دینی ہے؟ (How much salary for {target}?)"
        elif not execute:
            reply = f"{confirm_message} (تصدیق کے لیے ہاں دبائیں)"
        else:
            try:
                from app.services.cashbook_service import create_expense
                await create_expense(ExpenseCreate(
                    category="salaries",
                    amount=amount,
                    payment_method=payment_method,
                    note=f"Salary paid to {target} via Voice AI"
                ))
                reply = f"✅ {target} کو Rs. {amount:.0f} تنخواہ ادا کی گئی۔"
            except Exception as ex:
                reply = f"⚠️ تنخواہ ریکارڈ نہیں ہو سکی: {str(ex)}"

    # ──────────────────────────────────────────────────────────────────────
    # 17. RECORD_SALE / UDHAAR (Single & Multi-Item Sales / Credit Khata)
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "create_order":
        intent = "create_order"

        is_credit = _matches_any(text_lower, ["udhaar", "udhar", "credit", "khata", "khatay", "khate", "khatey", "ادھار", "کھاتہ", "کھاتے", "کھاتا"])
        sale_method = "credit" if is_credit else payment_method

        if multi_line_items:
            order_line_items = []
            item_descriptions = []
            calculated_total = 0.0

            worth = _rupee_worth(raw_text) if len(multi_line_items) == 1 else 0.0
            for prod, qty in multi_line_items:
                price = prod.get("selling_price") or prod.get("sale_price") or 0.0
                if worth > 0 and price > 0:
                    # "400 کی چینی" = sugar worth Rs. 400 → quantity = amount / price
                    qty = round(worth / price, 2)
                order_line_items.append(OrderLineItem(product_id=prod["id"], quantity=qty))
                line_total = price * qty
                calculated_total += line_total
                unit_str = prod.get("unit", "kg")
                item_descriptions.append(f"{_fmt_qty(qty)} {unit_str} {prod['name']}")

            # Discount extraction
            discount = 0.0
            disc_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:discount|riayat|kam|ڈسکاؤنٹ|رعایت|کم)", text_lower)
            if disc_match:
                try:
                    discount = float(disc_match.group(1))
                except ValueError:
                    pass

            base_total = amount if (amount > 0 and _matches_any(text_lower, ["روپے", "rupay", "rs", "rupees"]) and len(multi_line_items) == 1) else (calculated_total if calculated_total > 0 else amount)
            final_total = max(0.0, base_total - discount)

            cust_name = matched_customer["name"] if matched_customer else "Walk-in Customer"
            entities = {
                "items": item_descriptions,
                "customer": cust_name,
                "payment_method": sale_method,
                "estimated_total": final_total,
                "discount": discount,
            }

            needs_confirmation = True
            cust_label = f"{cust_name} کے کھاتے ({sale_method.upper()})" if is_credit else f"{cust_name} ({sale_method.upper()})"
            disc_text = f" (رعایت: Rs. {discount:.0f})" if discount > 0 else ""
            confirm_message = (
                f"{cust_label} میں {', '.join(item_descriptions)} (Rs. {final_total:.0f}{disc_text}) ادھار درج کریں؟"
                if is_credit else
                f"{cust_name} کے لیے {', '.join(item_descriptions)} (Rs. {final_total:.0f}{disc_text}) فروخت ریکارڈ کریں؟"
            )

            if not execute:
                reply = f"{confirm_message} (تصدیق کے لیے ہاں دبائیں)"
            else:
                try:
                    order_res = await create_order(OrderCreate(
                        line_items=order_line_items,
                        discount=discount,
                        payment_method=sale_method,
                        amount_paid_now=0.0 if is_credit else final_total,
                        customer_id=matched_customer["id"] if matched_customer else None,
                        client_id=f"voice_{action_id}" if action_id else None
                    ), created_by=(user or {}).get("_id"), allow_over_limit=(user or {}).get("role") == "owner")
                    items_str = ', '.join(item_descriptions)
                    cust_info = f" ({matched_customer['name']} کے کھاتے میں درج)" if matched_customer and is_credit else ""
                    reply = f"✅ فروخت کا آرڈر مکمل ہوا{cust_info}! آئٹمز: {items_str}۔ کل بل: Rs. {final_total:.0f}{disc_text}۔"
                except Exception as ex:
                    reply = f"⚠️ آرڈر ریکارڈ نہیں ہو سکا: {str(ex)}"
        else:
            reply = "براہ کرم پروڈکٹ کا نام اور مقدار بتائیں تاکہ فروخت درج ہو سکے۔"

    # ──────────────────────────────────────────────────────────────────────
    # 18. UNKNOWN INTENT (Helpful Contextual Fallback)
    # ──────────────────────────────────────────────────────────────────────
    elif predicted == "generate_bill":
        intent = "generate_bill"
        from app.services.order_service import get_orders
        own_only = (user or {}).get("role") == "employee"
        orders = await get_orders(limit=200, created_by=(user or {}).get("_id") if own_only else None)
        if matched_customer:
            orders = [o for o in orders if o.get("customer_id") == matched_customer["id"]]
        if orders:
            o = orders[0]  # newest first
            label = o.get("invoice_no") or str(o["id"])[:8]
            entities = {
                "order_id": o["id"], "invoice_no": o.get("invoice_no"), "total": o.get("total_amount", 0.0),
                "customer": o.get("customer_name"), "invoice_url": f"/api/invoice/{o['id']}/pdf",
            }
            reply = f"🧾 بل نمبر {label} — کل Rs. {o.get('total_amount', 0.0):.0f}۔ پی ڈی ایف کھولنے یا بھیجنے کے لیے بٹن دبائیں۔"
        else:
            reply = "کوئی بل نہیں ملا۔ (No bill found.)"

    elif low_confidence:
        intent = "unknown"
        entities = {"raw_text": raw_text}
        reply = "⚠️ کمانڈ واضح نہیں تھی، براہ کرم دوبارہ بولیں یا ٹچ اسکرین استعمال کریں۔ (Please say that again or use the touch screen.)"

    else:
        intent = "unknown"
        entities = {"raw_text": raw_text}
        reply = (
            "⚠️ کمانڈ سمجھ نہیں آئی۔ آپ یہ بول سکتے ہیں:\n"
            "• 'Ali ne 500 rupay diye' (ادائیگی وصولی)\n"
            "• 'Tariq ko 2 kilo chawal udhaar becho' (ادھار سیل)\n"
            "• 'Chawal ka stock check karo' (اسٹاک چیک)\n"
            "• 'Chawal ka rate kya hai' (پروڈکٹ ریٹ)\n"
            "• 'Ali ko phone karo' (کسٹمر کال)\n"
            "• '1000 ka note diya 350 ka bill' (بقایا حساب)\n"
            "• 'Ali ka khata batao' (بقایہ کھاتہ)\n"
            "• 'Aaj ki sale kitni hui' (روزانہ کی سیل رپورٹ)\n"
            "• 'Bijli ka bill 2000 rupay' (دکان کا خرچہ)"
        )

    intent = intent.lower()
    role = (user or {}).get("role", "owner")
    if role == "employee":
        refused = intent not in EMPLOYEE_INTENTS
        if intent == "mark_attendance" and entities.get("employee_id") != (user or {}).get("employee_id"):
            refused = True
        if intent == "mark_attendance" and entities.get("status") != "present":
            refused = True
        if refused:
            return {
                "intent": intent, "entities": {}, "raw_text": raw_text,
                "reply": "⛔ یہ کمانڈ صرف دکان کے مالک کے لیے ہے۔ (This command is for the shop owner only.)",
                "needs_confirmation": False, "confirm_message": None, "whatsapp_url": None,
                "phone_url": None, "follow_up_prompt": None, "refused": True,
            }
    if intent not in MUTATING_INTENTS:
        needs_confirmation = False

    return {
        "intent": intent,
        "entities": entities,
        "reply": reply,
        "raw_text": raw_text,
        "needs_confirmation": needs_confirmation,
        "confirm_message": confirm_message,
        "whatsapp_url": whatsapp_url,
        "phone_url": entities.get("phone_url"),
        "follow_up_prompt": follow_up_prompt,
        "confidence": round(confidence, 3),
    }

