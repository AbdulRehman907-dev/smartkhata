"""Voice command engine for Smart Khata (SRS FR-05, FR-14).

A command is spoken or typed in Urdu, Roman Urdu or English. The trained classifier
(intent_model.py) decides what kind of command it is; the rules in this file read the
amounts, quantities, people and products in it.

A command that changes data is only proposed at first. The router signs the proposal's
"plan" (exactly what would be written) into a 60-second token. When the user confirms,
the command is worked out again and carried out only if the same plan comes out;
otherwise nothing is written and the user is asked to say it again.
"""
import math
import re
import unicodedata
import urllib.parse
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set, Tuple

from app.database import get_current_shop, get_database
from app.models.schemas import AttendanceMark, CustomerPayment, ExpenseCreate, OrderCreate, OrderLineItem
from app.services.cashbook_service import get_dashboard_metrics
from app.services.customer_service import get_customers, record_customer_payment
from app.services.employee_service import get_employees, mark_attendance
from app.services.forecast_service import generate_demand_forecast
from app.services.intent_model import CONFIDENCE_THRESHOLD, predict_intent
from app.services.inventory_service import adjust_stock, get_products
from app.services.order_service import create_order

_whisper_model = None

MAX_VOICE_AMOUNT = 10_000_000  # Rs. 1 crore: a larger spoken amount is almost surely misheard
_CONFIRM_SUFFIX = " (تصدیق کے لیے ہاں دبائیں)"

# Intents an employee may use (SRS Table 4.16 / FR-05). Everything else is owner-only.
EMPLOYEE_INTENTS = {"check_stock", "check_price", "create_order", "mark_attendance", "calculate_change", "generate_bill", "unknown"}
# Intents that change stock, money, or staff records and must be confirmed first.
MUTATING_INTENTS = {"supplier_payment", "add_expense", "record_payment", "add_customer", "update_customer",
                    "add_product", "add_stock", "mark_attendance", "pay_salary", "create_order"}
# Money and stock changes that are never recorded from a question, a "not" or a promise.
_BLOCKABLE = {"supplier_payment", "add_expense", "record_payment", "add_stock", "pay_salary", "create_order"}


class VoiceActionChanged(Exception):
    """The confirmed command no longer works out to what the user was shown."""

    def __init__(self, reason: str = ""):
        super().__init__(
            "کمانڈ کی تفصیل بدل گئی ہے، کچھ محفوظ نہیں ہوا۔ براہ کرم دوبارہ بولیں۔ "
            "(Something changed since you confirmed, so nothing was saved. Please say the command again.)"
            + (f" {reason}" if reason else "")
        )


def _words(spec: Dict[Any, str]) -> Dict[str, Any]:
    return {w: key for key, words in spec.items() for w in words.split()}


# ---------------------------------------------------------------------------
# Vocabulary
# ---------------------------------------------------------------------------
_NUMBER_WORDS: Dict[str, float] = _words({
    1: "ek aik ik ikk one ایک اک", 2: "do two دو", 3: "teen tin three تین", 4: "char chaar four چار",
    5: "paanch panch panj punj five پانچ پنج", 6: "chhe che chay chhay chhey six چھ چھے", 7: "saat sat seven سات",
    8: "aath ath eight آٹھ اٹھ", 9: "nau no nine نو", 10: "das dus ten دس",
    11: "gyarah gyara giyarah giyara eleven گیارہ", 12: "barah bara baara baarah twelve بارہ",
    13: "terah tera thirteen تیرہ", 14: "chaudah chauda chodah choda fourteen چودہ",
    15: "pandrah pandra pandreh fifteen پندرہ", 16: "solah sola sixteen سولہ", 17: "satrah satra seventeen سترہ",
    18: "atharah athara attharah eighteen اٹھارہ", 19: "unnees unees unnis unis unveeh nineteen انیس",
    20: "bees bis veeh twenty بیس",
    21: "ikkees ikkis اکیس", 22: "baees bais baais بائیس", 23: "teis tais teyis تئیس", 24: "chaubees chobees chaubis چوبیس",
    25: "pachees pachis پچیس", 26: "chhabbees chabbis chhabis چھبیس", 27: "sattaees sattais ستائیس",
    28: "atthaees atthais athais اٹھائیس", 29: "unattees untees untis انتیس", 30: "tees tis thirty تیس",
    31: "ikattees iktees iktis اکتیس", 32: "battees battis بتیس", 33: "taintees tetees tentis تینتیس",
    34: "chauntees chontees chontis چونتیس", 35: "paintees pentees paintis پینتیس", 36: "chhattees chattis چھتیس",
    37: "saintees sentees saintis سینتیس", 38: "artees adtees artis اڑتیس", 39: "untalees untalis انتالیس",
    40: "chalees chalis chaalis forty چالیس", 41: "iktalees iktalis اکتالیس", 42: "bayalees bialees bayalis بیالیس",
    43: "taintalees tentalis تینتالیس", 44: "chawalees chuwalis chawalis چوالیس",
    45: "paintalees pentalis paintalis پینتالیس", 46: "chhiyalees chiyalis چھیالیس", 47: "saintalees sentalis سینتالیس",
    48: "artalees adtalis artalis اڑتالیس", 49: "unchaas unchas انچاس", 50: "pachaas pachas panjah fifty پچاس",
    51: "ikyavan ikawan ikyawan اکیاون", 52: "bavan baawan bawan باون", 53: "trepan tirpan ترپن",
    54: "chavan chauwan chowan چون", 55: "pachpan پچپن", 56: "chhappan chappan چھپن", 57: "sattavan sattawan ستاون",
    58: "athavan athawan اٹھاون", 59: "unsath unsaath انسٹھ", 60: "saath sath sixty ساٹھ", 61: "iksath iksaath اکسٹھ",
    62: "basath basaath باسٹھ", 63: "tresath tirsath تریسٹھ", 64: "chausath chonsath چونسٹھ", 65: "painsath pensath پینسٹھ",
    66: "chhiyasath chiyasath چھیاسٹھ", 67: "sarsath sarsaath سڑسٹھ", 68: "arsath adsath اڑسٹھ", 69: "unhattar انہتر",
    70: "sattar seventy ستر", 71: "ikhattar اکہتر", 72: "bahattar بہتر", 73: "tihattar تہتر", 74: "chauhattar چوہتر",
    75: "pachattar pachhattar pachhatar پچہتر", 76: "chhihattar چھہتر", 77: "sathattar ستتر", 78: "athattar اٹھہتر",
    79: "unasi unnasi اناسی", 80: "assi assee eighty اسی", 81: "ikyasi ikasi ikiyasi ikyaasi اکیاسی", 82: "bayasi بیاسی", 83: "tirasi تراسی",
    84: "chaurasi چوراسی", 85: "pachasi پچاسی", 86: "chhiyasi چھیاسی", 87: "sattasi ستاسی", 88: "athasi اٹھاسی",
    89: "navasi nawasi نواسی", 90: "nabbe nawway navve naway ninety نوے", 91: "ikyanve اکانوے", 92: "banve banway بانوے",
    93: "tiranve ترانوے", 94: "chauranve چورانوے", 95: "pachanve پچانوے", 96: "chhiyanve چھیانوے", 97: "sattanve ستانوے",
    98: "athanve اٹھانوے", 99: "ninyanve ninnanve ننانوے",
})
_ENGLISH_TENS = {"twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"}
_ENGLISH_UNITS = {"one", "two", "three", "four", "five", "six", "seven", "eight", "nine"}
_FRACTIONS: Dict[str, float] = _words({
    0.5: "aadha adha aadhi adhi aadhe half آدھا آدھی آدھے ادھا", 1.5: "dedh derh ڈیڑھ", 2.5: "dhai dhaai ڈھائی",
})
_MULTIPLIERS: Dict[str, float] = _words({
    100: "sau so سو س hundred", 1000: "hazar hazaar hajar hazzar ہزار thousand",
    100_000: "lakh laakh lac lakhs lacs لاکھ", 10_000_000: "crore karor karod kror crores کروڑ",
})
_RUN_ONLY_MULTIPLIERS = {"so", "س"}  # count only straight after a number ("5 so", "5 س")
_MODIFIERS: Dict[str, float] = _words({
    0.5: "saarhe sarhe saade sade ساڑھے", 0.25: "sawa sava سوا", -0.25: "pone paune pona pauna paunaa پونے پونا پونی",
})
# Number words that are also ordinary words ("de do" = give, "saath" = with, "اسی" = this very):
# numbers only before a multiplier, a money word or a unit.
_AMBIGUOUS = {"do", "che", "chay", "ath", "nau", "saath", "sath", "sat", "tin", "bis", "tis", "ik", "sattar",
              "دو", "نو", "اسی", "بہتر", "ستر", "چون", "اٹھ"}
# Even more common words ("no", "bara" = big, "tera" = your): numbers only before a multiplier or money word.
_STRICT_AMBIGUOUS = {"no", "bara", "tera"}
# Old name, still imported by the audit tests.
_URDU_NUM_WORDS: Dict[str, float] = {**_NUMBER_WORDS, **_FRACTIONS, **_MULTIPLIERS}

_MONEY = set("rupay rupaye rupees rupee rupiya rupiye rupya rs pkr روپے روپیہ روپیے روپئے روپیا".split())
_WORTH = set("ki ka ke k کی کا کے".split())  # "500 k chawal" = "500 ke chawal" as typed
_TIME = set("din dino dinon roz mahine mahina maheene hafte hafta saal sal ghante ghanta minute minat baje tarikh tarik tareek tarekh "
            "tareekh day days week weeks month months year years hour hours دن دنوں روز مہینے مہینہ ہفتے ہفتہ سال "
            "گھنٹے گھنٹہ منٹ بجے تاریخ".split())
_BALANCE_WORDS = set("baqi baki baaqi baqaya bakaya baqaaya balance pending reh rehte بقایا بقایہ باقی".split())
# "100 ki riayat", "100 rupay chhod do" (let go), "100 kam kar do": money taken off the bill.
_DISCOUNT_WORDS = set("discount riayat riyayat rayat kam chhoot chhot off chhod chhodo chhoro chhor chod chodo chor choro "
                      "chhad chhado maaf maf less رعایت کم چھوٹ چھوڑ چھوڑو چھوڑدو معاف".split())
_PERCENT = set("% percent fisad feesad فیصد".split())
_IN_WORDS = {"mein", "main", "میں"}
_FROM_WORDS = {"se", "سے"}

_UNIT_OF: Dict[str, str] = _words({
    "kg": "kg kilo kilos kgs kilogram kilograms کلو کیلو کلوگرام", "gram": "gram grams gm gms graam گرام",
    "litre": "litre liter litres liters ltr لیٹر", "ml": "ml millilitre milliliter",
    "piece": "piece pieces pc pcs adad dana daana nag دانہ دانے عدد نگ", "dozen": "dozen darjan darjun درجن",
    "packet": "packet packets pkt paket pack پیکٹ", "bori": "bori boriyan bag بوری بوریاں",
    "box": "box dabba dabbe ڈبہ ڈبے ڈبا", "bottle": "bottle botal بوتل", "paao": "paao pao paav paa پاؤ پاو",
    # Old weights still said in shops, and a tray of eggs (22 Dec 2026)
    "seer": "seer ser سیر", "chatank": "chatank chatak chhatank chhatak چھٹانک چھٹانک", "mann": "mann maund",
    "tray": "tray trey ٹرے",
})
# 1 bori = 50 kg, 1 paao = a quarter, 1 seer = 1 kg as shops use it today (the old seer was 0.93 kg),
# 1 chatank = a sixteenth of a seer, 1 mann (maund) = 40 seer, 1 tray = 30 eggs
_MASS = {"kg": 1.0, "gram": 0.001, "paao": 0.25, "bori": 50.0, "seer": 1.0, "chatank": 0.0625, "mann": 40.0}
_VOLUME = {"litre": 1.0, "ml": 0.001, "paao": 0.25}
_COUNT = {"piece": 1.0, "dozen": 12.0, "tray": 30.0}
_BASE_FACTOR = {"gram": 0.001, "ml": 0.001, "paao": 0.25, "dozen": 12.0, "bori": 50.0, "chatank": 0.0625,
                "mann": 40.0, "tray": 30.0}
_WHOLE_UNITS = {"piece", "packet", "box", "bottle"}  # cannot be sold in parts
_PRODUCT_UNITS = {"kg", "litre", "piece", "packet", "bori", "gram", "dozen", "box"}  # units the app offers

_NEGATION = set("nahi nahin nhi nahee nahe mat not never didnt نہیں نہی نہ مت".split())
_QUESTION = set("kya ? ؟ kitna kitne kitni کتنا کتنے کتنی".split())
_FUTURE = set("dega degi denge dengi doonga dunga dungi doongi karega karegi karenge karunga karungi ayega aayega "
              "aaega ayegi aayegi lega legi lenge bhejega bhejegi bhejenge ga gi ge دیگا دےگا دیگی دینگے کریگا "
              "کرےگا گا گی گے".split())
_RETURN_WORDS = set("wapas waapis wapis waps return returned refund lauta lautaya lotaya واپس ریفنڈ لوٹایا".split())
# Speech-to-text also writes کھاتہ as خاطہ or خاتہ.
_CREDIT_WORDS = set("udhaar udhar udhaar credit khata khatay khate khatey kitaab ادھار کھاتہ کھاتے کھاتا خاطہ خاطے "
                    "خاتہ خاتے".split())
_ARRIVAL = set("aayi aaya aaye aai ayi aya aye aagayi aagaya aagaye pohanchi pohancha pohanche pahunchi pahuncha "
               "delivery mangwaya mangwayi mangwai mangwaye آئی آیا آئے آگئی آگیا پہنچی پہنچا پہنچے ڈیلیوری منگوایا "
               "منگوائی منگوائے".split())
_KHATA_WORDS = set("khata khaata khate hisaab hisab baqaya bakaya balance udhaar udhar record statement detail "
                   "کھاتہ کھاتا خاطہ خاتہ خاطا خاتا حساب بقایا ادھار ریکارڈ اسٹیٹمنٹ سٹیٹمنٹ تفصیل".split())
# "Ali ka record / hisaab / statement do": show that customer's monthly statement.
_STATEMENT_WORDS = set("record statement hisaab hisab detail ریکارڈ اسٹیٹمنٹ سٹیٹمنٹ حساب تفصیل".split())
_STATEMENT_PHRASES = ["کھاتہ دکھاؤ", "کھاتا دکھاؤ", "khata dikhao", "khata dikhaao"]

_SPLIT_WORDS = set("aur and or te plus اور تے , ، ; ؛ . ۔ |".split())
_WITH_WORDS = {"saath", "sath", "ساتھ"}

# Product groups: words that put a product in the group, and words that name the group when spoken.
_PRODUCT_GROUPS = [
    ({"rice", "chawal", "چاول", "basmati"}, {"chawal", "chawel", "chaawal", "chaval", "chaul", "چاول", "چول", "rice", "basmati"}),
    ({"atta", "aata", "flour", "wheat", "آٹا"}, {"atta", "aata", "آٹا", "اٹا", "flour", "chakki"}),
    ({"sugar", "cheeni", "chini", "چینی"}, {"cheeni", "chini", "cheni", "shakar", "شکر", "چینی", "sugar", "khand", "کھنڈ"}),
    ({"oil", "tel", "تیل"}, {"tel", "tail", "تیل", "oil"}),
    ({"ghee", "ghi", "گھی", "banaspati"}, {"ghee", "ghi", "گھی", "گھیو", "banaspati"}),
    ({"tea", "chai", "chaye", "patti", "پتی", "چائے"}, {"chai", "chaye", "chaey", "chae", "چائے", "چاۓ", "patti", "pati", "پتی", "tea"}),
    ({"daal", "dal", "lentil", "lentils", "دال"}, {"daal", "dal", "دال", "lentil", "lentils"}),
    ({"milk", "doodh", "دودھ"}, {"doodh", "dudh", "دودھ", "milk"}),
    ({"soap", "sabun", "صابن"}, {"sabun", "saban", "صابن", "soap"}),
    ({"egg", "eggs", "anda", "anday", "انڈے", "انڈا"}, {"anda", "anday", "ande", "andey", "انڈے", "انڈا", "egg", "eggs"}),
    ({"salt", "namak", "نمک"}, {"namak", "نمک", "salt"}),
]
# Punjabi and other everyday names for the same goods (22 Dec 2026): "chol" (rice), "loon" (salt), "gheo" (ghee),
# "chaa" (tea). They count like the names above, so a shop's rice is found when a customer says "chol". A shop adds
# its own names on each product (product "aliases"); USE_REGIONAL_NAMES is only switched off to measure the gain.
_REGIONAL_NAMES = [
    ({"rice", "chawal", "چاول", "basmati"}, {"chol", "chool", "chaol", "chawl", "chaawl", "chowl", "چاؤل", "چوَل", "چوول"}),
    ({"sugar", "cheeni", "chini", "چینی"}, {"shakkar", "chinni", "cheenee", "کھنڈ", "khand"}),
    ({"salt", "namak", "نمک"}, {"loon", "lun", "loun", "loonh", "لون", "لوݨ", "لوں"}),
    ({"ghee", "ghi", "گھی", "banaspati"}, {"gheo", "ghio", "gheu", "گھیو"}),
    ({"tea", "chai", "chaye", "patti", "پتی", "چائے"}, {"chaa", "chaah", "چاء", "چاہ"}),
    ({"milk", "doodh", "دودھ"}, {"duddh", "dudd", "دُدھ", "ددھ"}),
    ({"egg", "eggs", "anda", "anday", "انڈے", "انڈا"}, {"aanday", "aande", "aanda", "aandey", "آنڈے", "آنڈا"}),
    ({"atta", "aata", "flour", "wheat", "آٹا"}, {"ata", "aataa", "ataa"}),
    ({"daal", "dal", "lentil", "lentils", "دال"}, {"dall", "daal"}),
    ({"soap", "sabun", "صابن"}, {"saboon", "sabon"}),
]
USE_REGIONAL_NAMES = True


def _product_groups() -> List[Tuple[Set[str], Set[str]]]:
    if not USE_REGIONAL_NAMES:
        return _PRODUCT_GROUPS
    return _PRODUCT_GROUPS + _REGIONAL_NAMES


# Roman spelling -> Urdu spelling of product words, so "cheeni" matches a product named "چینی".
_PRODUCT_WORDS = {
    "cheeni": "چینی", "chini": "چینی", "chawal": "چاول", "chaawal": "چاول", "atta": "آٹا", "aata": "آٹا", "tel": "تیل",
    "ghee": "گھی", "ghi": "گھی", "patti": "پتی", "pati": "پتی", "chai": "چائے", "chaye": "چائے", "daal": "دال",
    "dal": "دال", "masoor": "مسور", "chana": "چنا", "channa": "چنا", "moong": "مونگ", "mash": "ماش", "doodh": "دودھ",
    "sabun": "صابن", "anday": "انڈے", "ande": "انڈے", "anda": "انڈا", "namak": "نمک", "besan": "بیسن", "maida": "میدہ",
    "suji": "سوجی", "sooji": "سوجی", "haldi": "ہلدی", "mirch": "مرچ", "dhania": "دھنیا", "gur": "گڑ", "shakar": "شکر",
    "desi": "دیسی", "lipton": "لپٹن", "tapal": "ٹپال", "pan": "پان", "masala": "مسالہ", "biscuit": "بسکٹ",
    "dahi": "دہی", "makhan": "مکھن", "surf": "سرف", "gandum": "گندم", "sirka": "سرکہ", "achar": "اچار",
    "double": "ڈبل", "roti": "روٹی", "pepsi": "پیپسی", "coke": "کوک", "coca": "کوکا", "cola": "کولا", "dalda": "ڈالڈا",
    "lux": "لکس", "nestle": "نیسلے", "sprite": "سپرائٹ",
}
_PRODUCT_WORDS_URDU: Dict[str, Set[str]] = {}
for _roman, _urdu in _PRODUCT_WORDS.items():
    _PRODUCT_WORDS_URDU.setdefault(_urdu, set()).add(_roman)
_PRODUCT_STOP = set("ka ki ke aur and the of wala wali کا کی کے اور والا والی".split())

# Urdu spelling -> Roman spellings of common names, so "علی" and "Ali" (or "Mehmood"
# and "Mahmood") are the same name.
_NAME_SPELLINGS = {
    "علی": "ali aly", "محمد": "muhammad mohammad mohammed muhammed mohamad mohd md", "احمد": "ahmad ahmed",
    "بلال": "bilal", "طارق": "tariq tarik", "محمود": "mahmood mehmood mahmud mehmud", "اسلم": "aslam",
    "سجاد": "sajjad sajad", "چودھری": "chaudhry chaudhary chaudhri choudhry ch", "حاجی": "haji", "حسن": "hassan hasan",
    "حسین": "hussain husain hussein", "خان": "khan", "عثمان": "usman osman uthman", "حمزہ": "hamza hamzah",
    "عمر": "umar omar omer", "وقاص": "waqas", "رانا": "rana", "خالد": "khalid", "اسد": "asad",
    "فاروق": "farooq farook faruq", "ناصر": "nasir", "راشد": "rashid", "عمران": "imran", "آصف": "asif",
    "زاہد": "zahid", "ساجد": "sajid", "عرفان": "irfan", "کامران": "kamran", "فیصل": "faisal faysal",
    "نعمان": "noman nauman numan", "شاہد": "shahid", "جاوید": "javed javaid", "اقبال": "iqbal", "اکرم": "akram",
    "رضا": "raza", "عباس": "abbas", "یوسف": "yousaf yusuf yousuf", "ابراہیم": "ibrahim", "اسماعیل": "ismail",
    "زبیر": "zubair", "رفیق": "rafiq rafique", "شفیق": "shafiq shafique", "صدیق": "siddique siddiq",
    "عبدل": "abdul", "رحمان": "rehman rahman", "غنی": "ghani", "بشیر": "bashir basheer", "نذیر": "nazir nazeer",
    "منیر": "munir muneer", "امین": "amin ameen", "قاسم": "qasim kasim", "ہارون": "haroon harun",
    "سلیم": "saleem salim", "کریم": "karim kareem", "نواز": "nawaz", "شہزاد": "shahzad", "ریاض": "riaz",
    "اعجاز": "ejaz ijaz", "افضل": "afzal", "اشرف": "ashraf", "مشتاق": "mushtaq", "ارشد": "arshad", "امجد": "amjad",
    "ماجد": "majid", "نوید": "naveed navid", "سعید": "saeed", "حمید": "hameed hamid", "وحید": "waheed wahid",
    "ظفر": "zafar", "اختر": "akhtar", "انور": "anwar", "اکبر": "akbar", "بابر": "babar", "طاہر": "tahir",
    "جمیل": "jameel jamil", "شکیل": "shakeel shakil", "عادل": "adil", "فہد": "fahad", "سلمان": "salman",
    "ثاقب": "saqib", "عامر": "amir aamir", "ندیم": "nadeem", "وسیم": "waseem wasim", "نسیم": "naseem",
    "تنویر": "tanveer tanvir", "ذیشان": "zeeshan", "شعیب": "shoaib", "حارث": "haris", "جنید": "junaid",
    "سہیل": "sohail suhail", "اویس": "owais awais", "قمر": "qamar", "نصیر": "naseer", "شوکت": "shaukat",
    "پرویز": "pervaiz parvez pervez", "عبداللہ": "abdullah", "ملک": "malik", "شیخ": "sheikh shaikh",
    "مرزا": "mirza", "سید": "syed sayed", "بٹ": "butt", "عزیز": "aziz", "لطیف": "latif lateef",
    "منظور": "manzoor", "ریحان": "rehan raihan", "فرحان": "farhan", "عدنان": "adnan", "کاشف": "kashif",
    "عاصم": "asim", "ستار": "sattar", "جبار": "jabbar", "غفار": "ghaffar", "فاطمہ": "fatima", "عائشہ": "ayesha aisha",
    "زینب": "zainab", "مریم": "maryam mariam", "دین": "din deen",
}
_NAME_CANON: Dict[str, str] = {}
for _urdu, _romans in _NAME_SPELLINGS.items():
    _NAME_CANON[_urdu] = _urdu
    for _r in _romans.split():
        _NAME_CANON.setdefault(_r, _urdu)
_NAME_STOP = set("ne ko ka ki ke se mein main par pe aur sahab sahib saab sb bhai ji jee wala wali wale mr mrs "
                 "da di dey دا دی دے "  # Punjabi ka/ki/ke: "Usman da khaata"
                 "صاحب بھائی جی والا والی والے نے کو کا کی کے سے میں پر اور".split())
# Name words that are also everyday words ("3 din pehle" = 3 days ago): they count only in a full name.
_WEAK_NAME_WORDS = {"دین"}
# Words in staff and supplier names that do not identify anyone on their own.
_ROLE_WORDS = set("cashier helper manager salesman staff munshi driver chowkidar guard worker employee traders trader "
                  "brothers bros store stores company co agency enterprises sons wholesale wholesaler distributor "
                  "distributors supplier suppliers dealer dealers mart shop کیشیئر ہیلپر ٹریڈرز برادرز اسٹور سٹور کمپنی "
                  "ایجنسی".split())
# Words that are never a customer's or product's name ("sab ka baqaya", "aaj ka stock").
_GENERAL = set("sab sabka sabhi saare sare tamam kul total all aaj aj kal is us iss uss mahine mahina hafte saal din "
               "dukan dukaan store shop customer customers grahak gahak logon log mera meri mere apna apni apne kis kisi "
               "kaun kon konsa kaunsa maal mal saman samaan stock har pura poora puri item items cheez product products "
               "khata hisaab udhaar baqaya rate price qeemat سب تمام کل آج اس دکان گاہک کسٹمر میرا میری اپنا کس کسی کون "
               "مال سامان ہر پورا".split())
_PRONOUNS = set("is us in un iss uss inn unn isko usko inko unko ye yeh wo woh aap ap hum mujhe mujh unhe inhe "
                "اس ان یہ وہ آپ ہم مجھے انہیں انھیں".split())
_TO_WORDS = {"ko", "کو"}
# Words dropped when reading a new customer's or product's name from a command.
_FILLER_WORDS = set(
    "add karo kardo kar do de dein dena shamil banao bana banana likho daalo dalo naya nayi new customer khata "
    "product item supplier dealer wholesaler ko ne ka ki ke da di dey دا دی دے se mein main par pe aur hai wala wali qeemat keemat qimat "
    "price rate rupay rupees rupaye rs paise paisay number phone fone mobile diye diya ada bheje payment kholo kholna "
    "khol open account register karna karen karein kijiye please plz zara ji jee sahab bhai naam name cheez saman "
    "samaan maal list store dukan shop fi per jiska jiski jinka jinki jis jo named called a an the bill bil note "
    "نیا نئی کسٹمر گاہک کھاتہ پروڈکٹ آئٹم سپلائر ڈیلر شامل کرو کریں دو دے کو نے کا کی کے سے میں پر اور ہے قیمت روپے "
    "روپیہ پیسے نمبر فون دیے دیا ادا والا والی کھولو نام فی".split())

_NOTE_WORDS = {"note", "nota", "noat", "نوٹ"}
_BILL_WORDS = {"bill", "bil", "بل"}
_GAVE_WORDS = {"diye", "diya", "dia", "دیے", "دیا"}
# "cash se" / "JazzCash se" says how the money moved; "Ali se" / "Ali ne" says who it came from.
_WALLET_WORDS = set("cash jazzcash jazz easypaisa easypesa paisa nayapay pay bank online transfer raast account card "
                    "کیش جاز ایزی پیسہ پے بینک آن لائن راست اکاؤنٹ کارڈ".split())
_FROM_PERSON = {"ne", "نے", "se", "سے"}
_GIVE_WORDS = set("do de dein dedo diyo دو دے دیں دیدو".split())
_GOODS_WORDS = set("saman samaan maal mal cheez cheezain sauda سامان مال چیز سودا".split())
# Salary is paid only through payroll (UC-07): never written down as a plain expense.
_SALARY_WORDS = set("tankhwah tankhwa tankhah tankha salary salaries تنخواہ تنخواہیں".split())
_ADVANCE_WORDS = set("advance peshgi peshgee پیشگی ایڈوانس".split())
_EXPENSE_CATEGORIES = [
    ("utilities", set("bijli electricity utility gas pani paani water internet wifi بجلی گیس پانی انٹرنیٹ".split())),
    ("rent", set("rent kiraya kiraaya کرایہ".split())),
    ("operations", set("chai petrol maintenance safai cleaning marammat marammat repair mistri transport مرمت چائے "
                       "پٹرول صفائی مستری".split())),
]
_CHAI_WORDS, _WATER_WORDS = {"chai", "چائے"}, {"pani", "paani", "پانی"}


def _expense_category(words: Set[str]) -> str:
    if words & _CHAI_WORDS and words & _WATER_WORDS:  # "chai pani": tea and snacks, not the water bill
        return "operations"
    return next((name for name, vocab in _EXPENSE_CATEGORIES if words & vocab), "misc")


# A sale on the khata said without "udhaar": "Ali ke naam likh do", "paise baad mein / kal dega / nahi diye".
_WRITE_WORDS = set("likh likho likhna likhdo likhlo likhen likhein likhiye likhde likhwa likhwao لکھ لکھو لکھنا لکھدو "
                   "لکھلو لکھیں".split())
_NAME_WORD = {"naam", "نام"}
_MONEY_NOUNS = set("paise paisay pese peise paisey raqam rakam payment paiment پیسے پیسہ رقم پیمنٹ".split())
_LATER_WORDS = set("baad later بعد".split())
_PAY_LATER_VERBS = set("dega degi denge dengi ga gi ge دیگا دےگا دیگی دینگے گا گی گے".split())
# Money paid now in a sale: "500 diye", "500 cash diye", "naqad 500".
_PAID_CUES = set("diye diya dia jama naqad naqd mile mila received paid دیے دیا جمع نقد ملے ملا".split())
_CASH_WORDS = {"naqad", "naqd", "cash", "نقد", "کیش"}
_TOOK_WORDS = set("liya liye lia lie li لیا لیے لی".split())
_GONE_WORDS = set("gaya gayi gaye gya gai gae گیا گئی گئے".split())
# Paying back udhaar: "udhaar chuka diya", "500 ka udhaar utara", "udhaar wapas kiya".
_REPAY_WORDS = set("chuka chukaya chukaye chukai chukta utara utaara utari utare utaar ada adaa bhara bhare bhari "
                   "چکایا چکا چکائے اتارا اتاری ادا بھرا بھرے".split())
_REQUEST_WORDS = set("maanga maange maangi mangay mange maang maango maangna mangna mangta mangti mangte chahiye chahie "
                     "chaiye chahye zaroorat zarurat مانگا مانگے مانگی مانگ مانگنا چاہیے چاہئے ضرورت".split())
_CONDITIONAL = set("agar agr اگر if".split())
# Stock: what adds to it, what lowers it, and what only asks about it.
_ADD_STOCK_WORDS = set("add adds added barha barhao barhaao barhado badha badhao badhado izafa izaafa izafah daalo dalo "
                       "daaldo daldo shamil plus restock received receive recieved increase increased purchased purchase "
                       "bought khareeda khareedi khareede kharida kharidi kharide laya layi laye laaya mila mili mile paa jama "
                       "اضافہ بڑھاؤ بڑھا ڈالو شامل جمع خریدا خریدی خریدے لایا لائی ملا ملی ملے".split())
_DECREASE_WORDS = set("ghatao ghata ghatado ghatana nikalo nikal nikaal nikaalo minus reduce reduced decrease remove hatao "
                      "kharab kharaab zaya zaaya zaye expire expired waste damaged damage toota tooti chori گھٹاؤ گھٹا نکالو "
                      "نکال خراب ضائع ٹوٹا ٹوٹی چوری ہٹاؤ".split())
# Goods broken, spoiled or stolen: a loss of stock, written off on the Inventory screen, never a sale.
_LOSS_WORDS = set("kharab kharaab zaya zaaya zaye expire expired waste damaged damage toot toota tooti toote tut tuta "
                  "tuti tute broke broken phat phata phati phate chori خراب ضائع ٹوٹ ٹوٹا ٹوٹی ٹوٹے پھٹ چوری".split())
_DECREASE_WORDS |= _LOSS_WORDS
_DO_VERBS = set("karo kar kardo karein karen karna karde کرو کر کریں کرنا کردو".split())
_SHOW_WORDS = set("batao bataao bata btao dikhao dikhaao dikha check chek dekho dekhna dekh بتاؤ بتا بتائیں دکھاؤ دکھا "
                  "چیک دیکھو".split())
_NEW_WORDS = set("naya nayi naye new add banao bana banana kholo khol kholna shamil register open create darj نیا نئی "
                 "نئے بناؤ بنا کھولو کھول شامل درج".split())
# Attendance: voice marks only today; a word for another day sends the user to the Attendance screen.
_OTHER_DAY = set("kal parson parsun parso yesterday tomorrow tarikh tareekh کل پرسوں تاریخ monday tuesday wednesday "
                 "thursday friday saturday sunday".split())
_ATTEND_WORDS = set("hazri haziri hazir haazir present absent chutti chhutti chuti leave late lait der pahuncha pahunchi "
                    "pohancha pohanchi حاضری حاضر غیرحاضر چھٹی لیٹ دیر".split())
_SELF_WORDS = set("main mein mai me hum میں ہم".split())
_EARN_WORDS = set("kamaya kamai kamaai kamayi kamaee munafa munafah profit sale sales sail bikri kamai کمایا کمائی منافع "
                  "سیل بکری".split())
_LOW_WORDS = set("kam khatam thoda thora low ختم کم".split())
_STOCK_NOUNS = set("maal mal saman samaan stock cheez cheezen cheezain item items مال سامان اسٹاک سٹاک چیز".split())
_WALA = set("wala wali wale waala waali waale والا والی والے".split())  # "50 wala sabun": the 50-rupee soap
# Words that, with goods and no buyer, can only mean putting them into stock ("50 kilo cheeni jama karo").
_STOCK_IN_WORDS = set("jama add adds added izafa izaafa izafah restock shamil جمع اضافہ شامل".split())
# "cheeni 2 kilo kam hai", "cheeni khatam ho gayi": a word after "kam" / "khatam" that makes it a state, not "20 kam".
_SHORT_AFTER = set("hai hain he h ho hogaya hogayi hogaye raha rahi rahe reh rah gaya gayi gaye ہے ہیں ہو رہا رہی گیا "
                   "گئی گئے".split())
_FULL_WORDS = set("poora pura poori puri poura sara saara sari saari tamam tamaam mukammal پورا پوری سارا ساری تمام "
                  "مکمل".split())
_EXPENSE_WORDS = set("kharcha kharche kharchay kharchey kharch kharchon expense expenses اخراجات خرچ خرچہ خرچے".split())
_PAY_WORDS = set("paid pay payment ada adaa ادا".split())

# ---------------------------------------------------------------------------
# Reading the text
# ---------------------------------------------------------------------------
_CHAR_FIX = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ۀ": "ہ", "ة": "ہ"})
_MARKS = re.compile(r"[ً-ٰٟۖ-ۭ​-‏‪-‮⁦-⁩]")
_PHONE = re.compile(r"(?<!\d)(?:\+?92|0)[\s-]?(3\d{2})[\s-]?(\d{7})(?!\d)")
_TOKEN = re.compile(
    r"\d{1,3}(?:,\d{3})+(?:\.\d+)?"       # 1,500 / 1,500,000
    r"|\d{1,2}(?:,\d{2})+,\d{3}(?:\.\d+)?"  # 1,50,000 (lakh grouping)
    r"|\d+(?:\.\d+)?|[^\W\d_]+|[^\w\s]"
)


# "½" (NFKC: "1⁄2"), "1/2", "1 1/2": halves and quarters only, never part of a date such as 5/12/2026.
_MIXED_FRACTION = re.compile(r"(?<![\d/.])(\d{1,3}) (1/2|1/4|3/4)(?![\d/])")
_FRACTION = re.compile(r"(?<![\d/.])(1/2|1/4|3/4)(?![\d/])")
_FRACTION_VALUE = {"1/2": 0.5, "1/4": 0.25, "3/4": 0.75}
# Short units written after a number: "200g", "1l", "2 ltrs", "1 dz".
_SHORT_UNITS = re.compile(r"(?<=\d) (g|l|lt|lts|ltrs|dz|doz)(?![^\W\d_])", re.IGNORECASE)
_SHORT_UNIT_NAME = {"g": "gram", "l": "litre", "lt": "litre", "lts": "litre", "ltrs": "litre", "dz": "dozen", "doz": "dozen"}
# "2k" / "1.5k" = thousand, only where "k" cannot be "ke" ("500 k chawal" is Rs. 500 of rice).
_THOUSAND_K = re.compile(r"(?<=\d) k(?=$|[\s,.;!?]+(?:$|rupay|rupaye|rupees|rs|pkr|ka|ki|ke|diye|diya|dia|de|do|cash|"
                         r"jazzcash|easypaisa|bank|se|mein|main|hai|hain|tha|thay|the|ada|aur|and|ko|wapas|jama|baqi)\b)",
                         re.IGNORECASE)


def _clean_text(text: str) -> str:
    """One spelling for the same letters, digits and spacing ('Rs.500' -> 'Rs 500', '۵۰۰' -> '500')."""
    t = unicodedata.normalize("NFKC", text or "").replace("⁄", "/").replace("∕", "/")
    t = _MARKS.sub("", t).translate(_CHAR_FIX)
    t = "".join(str(unicodedata.digit(ch)) if ch.isdigit() and not ch.isascii() else ch for ch in t)
    t = re.sub(r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])", " ", t)  # "500rs" -> "500 rs", "5س" -> "5 س"
    t = re.sub(r"\b(rs|pkr)\s*\.", r"\1 ", t, flags=re.IGNORECASE)
    t = re.sub(r"\s+", " ", t).strip()
    t = _MIXED_FRACTION.sub(lambda m: f"{int(m.group(1)) + _FRACTION_VALUE[m.group(2)]:g}", t)
    t = _FRACTION.sub(lambda m: f"{_FRACTION_VALUE[m.group(1)]:g}", t)
    t = _SHORT_UNITS.sub(lambda m: " " + _SHORT_UNIT_NAME[m.group(1).lower()], t)
    return _THOUSAND_K.sub(" hazar", t)


# Digits said as words, as people read out a phone number ("zero three double zero ..."): English (also heard in
# Urdu script), Urdu and Punjabi. "for", "to" and "no" are left out: they are far more often plain words.
_DIGIT_WORDS = {w: str(d) for d, words in enumerate((
    "zero zeero ziro sifar sifr صفر زیرو",
    "one ek aik ik ikk ون ایک اک",
    "two do du ٹو دو",
    "three teen tin tinn tree تھری تین تن",
    "four char chaar فور چار",
    "five panch paanch panj فائیو فایو پانچ پنج",
    "six chay chhe che chhay chhah سکس چھ چھے",
    "seven saat sat satt سیون سات ست",
    "eight aath ath atth ایٹ آٹھ اٹھ",
    "nine nau nao naun نائن نو",
)) for w in words.split()}
_REPEAT_WORDS = {"double": 2, "dubble": 2, "ڈبل": 2, "triple": 3, "tripple": 3, "ٹرپل": 3}
_PHONE_LEAD = {"number", "nambar", "numbr", "nmbr", "phone", "fone", "mobile", "mobail", "contact", "نمبر", "فون", "موبائل"}


def _spoken_phone(text: str) -> str:
    """'number zero three double zero 1234567' -> 'number 03001234567'. Only a run of three or more number words
    with a zero, a 'double' or 'triple', or 'number' before it is a phone number: 'do kilo cheeni do' stays."""
    toks = text.split()
    out: List[str] = []
    i = 0
    while i < len(toks):
        j, digits, lead = i, "", out[-1].lower() if out else ""
        while j < len(toks):
            w = toks[j].lower()
            if w in _DIGIT_WORDS:
                digits += _DIGIT_WORDS[w]
            elif w in _REPEAT_WORDS and j + 1 < len(toks) and toks[j + 1].lower() in _DIGIT_WORDS:
                digits += _DIGIT_WORDS[toks[j + 1].lower()] * _REPEAT_WORDS[w]
                j += 1
            elif w.isdigit() and w.isascii() and j > i:
                digits += w
            else:
                break
            j += 1
        words = toks[i:j]
        spoken = [w for w in words if not w.isdigit()]
        if len(words) >= 3 and len(spoken) >= 2 and (
                lead in _PHONE_LEAD or any(_DIGIT_WORDS.get(w.lower()) == "0" or w.lower() in _REPEAT_WORDS
                                           for w in words)):
            out.append(digits)
            i = j
        else:
            out.append(toks[i])
            i += 1
    return " ".join(out) if out != toks else text


# The Urdu recogniser writes a spoken "zero" before digits as the letter ز ("ز3006945907" for 0300 6945907, build 8
# phone, 15 Dec); some recognisers leave that first zero out ("300 6945907").
_ZE_ZERO = re.compile(r"(?<!\w)ز\s*(?=\d)")
_NO_LEAD_ZERO = re.compile(r"(?<![\d+])(3\d{2})[\s-]?(\d{7})(?!\d)")


def _normalize_phones(text: str) -> str:
    """'+92 300 1234567', '0300-1234567', 'zero three double zero ...', 'ز3001234567', '300 1234567'
    -> '03001234567', one token."""
    t = _PHONE.sub(lambda m: f"03{m.group(1)[1:]}{m.group(2)}", _ZE_ZERO.sub("0", _spoken_phone(text)))
    return _NO_LEAD_ZERO.sub(lambda m: f"0{m.group(1)}{m.group(2)}", t)


def _prep(text: str) -> str:
    return _normalize_phones(_clean_text(text))


def _tokens(text: str) -> List[str]:
    return _TOKEN.findall(text.lower())


def _phone_digits(tok: str) -> Optional[str]:
    d = re.sub(r"[^\d]", "", tok or "")
    if d.startswith("0092"):
        d = "0" + d[4:]
    elif d.startswith("92") and len(d) == 12:
        d = "0" + d[2:]
    return d if re.fullmatch(r"03\d{9}", d) else None


# ---------------------------------------------------------------------------
# Numbers
# ---------------------------------------------------------------------------
def _digit_value(tok: str) -> Optional[float]:
    if not tok[:1].isdigit():
        return None
    plain = tok.replace(",", "")
    whole = plain.split(".")[0]
    if len(whole) >= 10 or (len(whole) >= 3 and whole.startswith("0")):
        return None  # a phone, ID card or account number, never an amount
    return float(plain)


def _numberish(tok: str) -> bool:
    return (_digit_value(tok) is not None or tok in _NUMBER_WORDS or tok in _FRACTIONS
            or (tok in _MULTIPLIERS and tok not in _RUN_ONLY_MULTIPLIERS))


def _counts_as_number(tok: str, nxt: str, after_modifier: bool) -> bool:
    if after_modifier:
        return True
    if tok in _STRICT_AMBIGUOUS:
        return (nxt in _MULTIPLIERS and nxt not in _RUN_ONLY_MULTIPLIERS) or nxt in _MONEY
    if tok in _AMBIGUOUS:
        return nxt in _MULTIPLIERS or nxt in _MONEY or nxt in _UNIT_OF
    return True


class _Runs:
    """Builds number runs such as 'do hazar paanch sau' (2500) or 'saarhe teen' (3.5)."""

    def __init__(self) -> None:
        self.runs: List[Tuple[float, int, int]] = []
        self._reset()

    def _reset(self) -> None:
        self.total = self.current = self.pending = self.mult = 0.0
        self.start = -1
        self.last = ""

    def begin(self, i: int) -> None:
        if self.start < 0:
            self.start = i

    def close(self, end: int) -> None:
        if self.start >= 0:
            value = self.total + self.current
            if value == 0 and self.pending:  # "sawa kilo" = 1.25 kilo
                value = 1.0 + self.pending
            if value > 0:
                self.runs.append((round(value, 6), self.start, end))
        self._reset()


def _number_runs(tokens: List[str]) -> List[Tuple[float, int, int]]:
    """Every number in the tokens as (value, first token, last token)."""
    r = _Runs()
    n = len(tokens)
    for i, t in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < n else ""
        value = _digit_value(t)
        if value is None:
            word = _NUMBER_WORDS.get(t, _FRACTIONS.get(t))
            if word is not None and _counts_as_number(t, nxt, r.last == "mod"):
                value = float(word)
        if value is not None:
            if r.start >= 0 and r.last == "tens" and t in _ENGLISH_UNITS:  # "twenty five"
                r.current += value
                r.last = "num"
                continue
            if r.start >= 0 and (r.last in ("num", "tens") or (r.last == "mult" and value >= r.mult)):
                r.close(i - 1)  # "teen chaar" (3 or 4), "2000 500": separate numbers
            r.begin(i)
            r.current += value + r.pending
            r.pending = 0.0
            r.last = "tens" if t in _ENGLISH_TENS else "num"
            continue
        mult = _MULTIPLIERS.get(t)
        if mult is not None and (t not in _RUN_ONLY_MULTIPLIERS or r.last in ("num", "tens")):
            r.begin(i)
            base = (r.current or 1.0) + r.pending
            r.pending = 0.0
            if mult >= 1000:
                r.total += base * mult
                r.current = 0.0
            else:
                r.current = base * mult
            r.last, r.mult = "mult", mult
            continue
        if t in _MODIFIERS and (_numberish(nxt) or nxt in _UNIT_OF):
            if r.start >= 0 and r.last != "mult":
                r.close(i - 1)
            r.begin(i)
            r.pending = _MODIFIERS[t]
            r.last = "mod"
            continue
        r.close(i - 1)
    r.close(n - 1)
    return r.runs


def _next_after(tokens: List[str], end: int) -> Tuple[bool, str, str]:
    """(money word follows?, next word, word after it), skipping one money word after a number."""
    j, n = end + 1, len(tokens)
    money = j < n and tokens[j] in _MONEY
    if money:
        j += 1
    return money, (tokens[j] if j < n else ""), (tokens[j + 1] if j + 1 < n else "")


def _discount_follows(nxt: str, nxt2: str) -> bool:
    """'100 riayat' / '100 ki riayat' / '100 rupay chhod do': the number is money taken off."""
    return nxt in _DISCOUNT_WORDS or (nxt in _WORTH and nxt2 in _DISCOUNT_WORDS)


def _amount_candidates(tokens: List[str]) -> List[Tuple[float, bool, int, int]]:
    """Numbers that can be money: not a quantity, a time, a balance left over, a discount or 'X mein se'.
    A number said with a money word is money even before a unit ('100 rupay kilo' is a price)."""
    out = []
    for value, s, e in _number_runs(tokens):
        money, nxt, nxt2 = _next_after(tokens, e)
        money = money or (s > 0 and tokens[s - 1] in _MONEY)
        if ((nxt in _UNIT_OF and not money) or nxt in _TIME or nxt in _BALANCE_WORDS or _discount_follows(nxt, nxt2)
                or nxt in _PERCENT or (nxt in _IN_WORDS and nxt2 in _FROM_WORDS)
                or (nxt in _WALA and nxt2 not in _NOTE_WORDS)):  # "50 wala sabun" (but "500 wala note" is money)
            continue
        out.append((value, money, s, e))
    return out


def _amount_from_tokens(tokens: List[str]) -> float:
    cands = _amount_candidates(tokens)
    money = [v for v, m, _, _ in cands if m]
    if money:
        return money[0]
    big = [v for v, _, _, _ in cands if v >= 10]
    if big:
        return max(big)
    return cands[0][0] if cands else 0.0


def _spoken_numbers(text: str) -> List[float]:
    """All numbers spoken in words or digits, e.g. 'ek hazar paanch sau' -> [1500.0]."""
    return [v for v, _, _ in _number_runs(_tokens(_prep(text)))]


def _extract_amount(text: str) -> float:
    """Money amount in a command (digits or spoken numbers). 0 when none is spoken."""
    return _amount_from_tokens(_tokens(_prep(text)))


def _fmt_qty(qty: float) -> str:
    return f"{round(qty, 3):g}"


def _rs(x: float) -> str:
    return f"Rs. {x:.0f}" if abs(x - round(x)) < 0.005 else f"Rs. {x:.2f}"


def _ceil2(x: float) -> float:
    return math.ceil(round(x * 100, 6)) / 100


# ---------------------------------------------------------------------------
# Quantities and units
# ---------------------------------------------------------------------------
def _plain_quantity(tokens: List[str], s: int, e: int) -> bool:
    money, nxt, _ = _next_after(tokens, e)
    if money or (s > 0 and tokens[s - 1] in _MONEY):
        return False
    return not (nxt in _WORTH or nxt in _TIME or nxt in _DISCOUNT_WORDS or nxt in _PERCENT or nxt in _WALA
                or nxt in _BALANCE_WORDS or nxt in _IN_WORDS or nxt in _PAID_CUES or nxt in _CASH_WORDS)


def _quantity_and_unit(tokens: List[str]) -> Tuple[Optional[float], Optional[str]]:
    """Quantity and the unit it was spoken in ('saarhe teen kilo' -> (3.5, 'kg')); (None, None) if none."""
    runs = _number_runs(tokens)
    for value, _, e in runs:
        nxt = tokens[e + 1] if e + 1 < len(tokens) else ""
        if nxt in _UNIT_OF:
            return value, _UNIT_OF[nxt]
    for value, s, e in runs:
        if _plain_quantity(tokens, s, e):
            return value, None
    for t in tokens:  # a unit with no number: "paao tel", "kilo cheeni"
        if t in _UNIT_OF:
            return 1.0, _UNIT_OF[t]
    return None, None


def _extract_quantity_from_segment(segment: str) -> float:
    """Quantity in kg, litres or pieces ('250 gram' -> 0.25, '1 bori' -> 50); 1 when none is spoken."""
    qty, unit = _quantity_and_unit(_tokens(_prep(segment)))
    if qty is None:
        return 1.0
    return round(qty * _BASE_FACTOR.get(unit or "", 1.0), 6)


def _worth_tokens(tokens: List[str]) -> float:
    for _, _, e in _number_runs(tokens):
        if e + 1 < len(tokens) and tokens[e + 1] in _UNIT_OF:
            return 0.0  # a unit quantity was spoken
    for value, _, e in _number_runs(tokens):
        _, nxt, _ = _next_after(tokens, e)
        if nxt in _WORTH:
            return value
    return 0.0


def _rupee_worth(segment: str) -> float:
    """Money value in 'Rs. X worth of <product>' phrasing ('400 کی چینی'); 0 when a unit quantity is spoken."""
    return _worth_tokens(_tokens(_prep(segment)))


def _unit_name(unit: str) -> str:
    u = (unit or "").strip().lower()
    return _UNIT_OF.get(u, u)


def _to_product_units(qty: float, spoken: Optional[str], product_unit: str) -> Optional[float]:
    """Spoken quantity in the product's own unit (250 gram of a kg product -> 0.25); None if they do not convert."""
    if spoken is None or spoken == product_unit:
        return qty
    for table in (_MASS, _VOLUME, _COUNT):
        if spoken in table and product_unit in table:
            return qty * table[spoken] / table[product_unit]
    return None


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------
def _pid(p: Dict[str, Any]) -> str:
    return str(p.get("id") or p.get("_id"))


def _price(p: Dict[str, Any]) -> float:
    return float(p.get("selling_price") or p.get("sale_price") or 0.0)


def _sig_words(name: str) -> List[str]:
    return list(_sig_words_cached(name))


@lru_cache(maxsize=4096)
def _sig_words_cached(name: str) -> Tuple[str, ...]:
    return tuple(w for w in _tokens(_clean_text(name))
                 if w.isalpha() and len(w) >= 2 and w not in _PRODUCT_STOP and w not in _UNIT_OF)


def _expand_product_words(words: Set[str]) -> Set[str]:
    out = set(words)
    for w in words:
        if w in _PRODUCT_WORDS:
            out.add(_PRODUCT_WORDS[w])
        out.update(_PRODUCT_WORDS_URDU.get(w, ()))
        if w.isascii() and w.isalpha() and len(w) >= 3:  # English plurals: "soaps" -> soap, "egg" -> eggs
            if w.endswith("ies") and len(w) >= 5:
                out.add(w[:-3] + "y")
            elif w.endswith("es") and len(w) >= 5:
                out.update({w[:-2], w[:-1]})
            elif w.endswith("s") and len(w) >= 4 and not w.endswith("ss"):
                out.add(w[:-1])
            else:
                out.add(w + "s")
    return out


def _product_score(words: Set[str], p: Dict[str, Any]) -> int:
    """Full name (or one of the shop's other names for it) said: 100+; otherwise 10 per word of the names said;
    +1 when its kind ('cheeni', 'chol') is said."""
    names = [_sig_words(p.get("name") or ""), _sig_words(p.get("urdu_name") or "")]
    names += [_sig_words(a) for a in (p.get("aliases") or []) if isinstance(a, str)]
    score = 0
    for ws in names:
        if ws and all(w in words for w in ws):
            score = max(score, 100 + len(ws))
    own = {w for ws in names for w in ws}
    if not score:
        score = 10 * len({w for w in own if w in words})
    if any(keys & own and aliases & words for keys, aliases in _product_groups()):
        score += 1
    return score


def _match_products(tokens: List[str], products: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The products the words name best: one, several (a tie) or none."""
    words = _expand_product_words({t for t in tokens if t.isalpha()})
    best: List[Dict[str, Any]] = []
    top = 0
    for p in products:
        s = _product_score(words, p)
        if s > top:
            best, top = [p], s
        elif s == top and s > 0:
            best.append(p)
    return best


def _match_single_product(segment: str, products: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    found = _match_products(_tokens(_prep(segment)), products)
    return found[0] if len(found) == 1 else None


def _segments(tokens: List[str]) -> List[List[str]]:
    """'2 kilo cheeni aur 1 kilo chawal' -> two parts; 'saath' (with) splits too, unless it is 60 ('saath rupay')."""
    segs: List[List[str]] = []
    cur: List[str] = []
    for i, t in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if t in _SPLIT_WORDS or (t in _WITH_WORDS and not (nxt in _UNIT_OF or nxt in _MONEY or nxt in _MULTIPLIERS)):
            if cur:
                segs.append(cur)
            cur = []
            continue
        cur.append(t)
    if cur:
        segs.append(cur)
    return segs


def _split_by_products(seg: List[str], products: List[Dict[str, Any]]) -> List[List[str]]:
    """'2 kilo cheeni 1 kilo chawal' / 'cheeni 2 kilo chawal 3 kilo': one part per product named.
    A number before the first product means each quantity comes before its product; otherwise after it."""
    if len(seg) < 3:
        return [seg]

    def put_verb(i: int) -> bool:  # "khate mein daal do" (put), not daal the lentil
        return seg[i] in ("daal", "dal") and ((i + 1 < len(seg) and seg[i + 1] in _GIVE_WORDS | _GAVE_WORDS | {"dena", "dijiye"})
                                              or (i > 0 and seg[i - 1] in _IN_WORDS | {"me"}))

    marks = [t.isalpha() and t not in _PRODUCT_STOP and t not in _UNIT_OF and not put_verb(i)
             and bool(_match_products([t], products)) for i, t in enumerate(seg)]
    spans: List[Tuple[int, int]] = []
    i = 0
    while i < len(seg):
        if not marks[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(seg):
            if marks[j + 1]:
                j += 1
            elif seg[j + 1] in _PRODUCT_STOP and j + 2 < len(seg) and marks[j + 2]:  # "Lipton ki chai"
                j += 2
            else:
                break
        spans.append((i, j))
        i = j + 1
    if len(spans) < 2:
        return [seg]
    parts: List[List[str]] = []
    if any(_numberish(t) or t in _UNIT_OF for t in seg[:spans[0][0]]):
        start = 0
        for k, (_, e) in enumerate(spans):
            end = e if k < len(spans) - 1 else len(seg) - 1
            parts.append(seg[start:end + 1])
            start = end + 1
    else:
        start = 0
        for s, _ in spans[1:]:
            parts.append(seg[start:s])
            start = s
        parts.append(seg[start:])
    return [p for p in parts if p]


def _without_name_size(seg: List[str], p: Dict[str, Any]) -> List[str]:
    """'Pepsi 500ml 3 do' -> 'Pepsi 3 do': a size that is part of the product's name is not the quantity."""
    sizes = set()
    for nm in (p.get("name"), p.get("urdu_name")):
        toks = _tokens(_prep(nm or ""))
        for value, _, e in _number_runs(toks):
            if e + 1 < len(toks) and toks[e + 1] in _UNIT_OF:
                sizes.add((round(value, 6), _UNIT_OF[toks[e + 1]]))
    if not sizes:
        return seg
    drop: Set[int] = set()
    for value, s, e in _number_runs(seg):
        if e + 1 < len(seg) and seg[e + 1] in _UNIT_OF and (round(value, 6), _UNIT_OF[seg[e + 1]]) in sizes:
            drop.update(range(s, e + 2))
    return [t for i, t in enumerate(seg) if i not in drop]


def _count_before_product(seg: List[str], p: Dict[str, Any]) -> Optional[float]:
    """'do sabun do', 'nau ande': a number word that is also an ordinary word, said right before the product."""
    for i, t in enumerate(seg[:-1]):
        if (t in _AMBIGUOUS or t in _STRICT_AMBIGUOUS) and t in _NUMBER_WORDS and _match_products([seg[i + 1]], [p]):
            return float(_NUMBER_WORDS[t])
    return None


class _Lines:
    """Products in a command: what can be sold, what is unclear, and why."""

    def __init__(self) -> None:
        self.lines: List[List[Any]] = []  # [product, quantity in the product's unit, from a Rs. amount?]
        self.ambiguous: List[List[Dict[str, Any]]] = []
        self.problems: List[str] = []
        self.rounding = 0.0  # discount that makes a Rs.-worth line cost exactly the amount said
        self.worth_used = False
        self.guessed: Set[str] = set()  # products whose quantity nobody said (taken as 1)

    def spoken(self) -> List[List[Any]]:
        """Lines whose quantity (or Rs. amount) was actually said."""
        return [line for line in self.lines if _pid(line[0]) not in self.guessed]


def _line_items(tokens: List[str], products: List[Dict[str, Any]]) -> _Lines:
    out = _Lines()
    by_id: Dict[str, List[Any]] = {}

    def add(seg: List[str]) -> bool:
        cands = _match_products(seg, products)
        if not cands:
            return False
        if len(cands) > 1:
            out.ambiguous.append(cands)
            return True
        p = cands[0]
        unit, price, name = _unit_name(p.get("unit") or ""), _price(p), p.get("name", "")
        seg = _without_name_size(seg, p)
        qty, spoken = _quantity_and_unit(seg)
        if qty is None:
            qty = _count_before_product(seg, p)
        from_worth = guessed = False
        if qty is None:
            worth = _worth_tokens(seg)
            if worth > 0 and price > 0:
                exact = worth / price
                if unit in _WHOLE_UNITS:
                    if abs(exact - round(exact)) > 1e-9:
                        out.problems.append(
                            f"⚠️ {name} {_rs(price)} فی {unit} ہے، {_rs(worth)} میں پورا {unit} نہیں آتا۔ "
                            f"({name} is {_rs(price)} per {unit}; {_rs(worth)} does not buy a whole {unit}.)")
                        return True
                    qty = float(round(exact))
                else:
                    qty = _ceil2(exact)
                out.rounding += qty * price - worth
                from_worth = out.worth_used = True
            else:
                qty, guessed = 1.0, True
        else:
            converted = _to_product_units(qty, spoken, unit)
            if converted is None:
                out.problems.append(
                    f"⚠️ {name} کا اسٹاک {unit} میں ہے، {spoken} میں نہیں۔ مقدار {unit} میں بولیں۔ "
                    f"({name} is stocked in {unit}, not {spoken}. Please say the quantity in {unit}.)")
                return True
            qty = converted
            # "6 ande" for eggs stocked in dozens: six eggs (half a dozen), not six dozen
            if spoken is None and unit == "dozen":
                exact_cost = qty * price / 12.0
                qty = math.ceil(qty / 12.0 * 1000 - 1e-6) / 1000  # rounded up, so only a discount evens it out
                if abs(qty * price - exact_cost) > 1e-9:  # 2 eggs = 0.167 dozen: bill the 2 eggs exactly
                    out.rounding += qty * price - exact_cost
                    out.worth_used = True
        qty = round(qty, 3)
        if unit in _WHOLE_UNITS and abs(qty - round(qty)) > 1e-9:
            out.problems.append(f"⚠️ {name} پورے {unit} میں بکتا ہے۔ ({name} is sold in whole {unit}s.)")
            return True
        pid = _pid(p)
        if pid in by_id:  # "2 kilo cheeni aur 3 kilo cheeni" = 5 kilo
            by_id[pid][1] = round(by_id[pid][1] + qty, 3)
            by_id[pid][2] = by_id[pid][2] or from_worth
            if not guessed:
                out.guessed.discard(pid)
        else:
            by_id[pid] = [p, qty, from_worth]
            out.lines.append(by_id[pid])
            if guessed:
                out.guessed.add(pid)
        return True

    segs = [part for seg in _segments(tokens) for part in _split_by_products(seg, products)]
    found = False
    for seg in segs:
        found = add(seg) or found
    if not found and len(segs) > 1:
        add(tokens)
    out.rounding = round(out.rounding, 2)
    return out


def _extract_multi_line_items(text: str, products: List[Dict[str, Any]]) -> List[Tuple[Dict[str, Any], float]]:
    """Products and quantities (in each product's unit) in a command such as '2 kilo chawal aur 1 litre tel'."""
    return [(p, q) for p, q, _ in _line_items(_tokens(_prep(text)), products).lines]


# ---------------------------------------------------------------------------
# People
# ---------------------------------------------------------------------------
def _canon(word: str) -> str:
    return _NAME_CANON.get(word, word)


def _name_tokens(name: str) -> List[str]:
    return [_canon(w) for w in _tokens(_clean_text(name)) if w.isalpha() and len(w) >= 2 and w not in _NAME_STOP]


# Urdu letter -> the Roman spellings it is written with ('-' = not written), so a customer saved
# as 'Alvi' is found when speech-to-text writes 'علوی', and one saved as 'بھٹی' when 'Bhatti' is said.
_SOUNDS = {
    "ا": "a aa e", "آ": "aa a", "ب": "b", "پ": "p", "ت": "t", "ٹ": "t", "ث": "s th", "ج": "j", "چ": "ch c",
    "ح": "h", "خ": "kh k", "د": "d", "ڈ": "d", "ذ": "z dh", "ر": "r", "ڑ": "r d", "ز": "z", "ژ": "zh z",
    "س": "s", "ش": "sh", "ص": "s", "ض": "z d", "ط": "t", "ظ": "z", "ع": "a aa e i o u -", "غ": "gh g",
    "ف": "f ph", "ق": "q k qu que", "ک": "k c ck", "گ": "g", "ل": "l", "م": "m", "ن": "n", "ں": "n -",
    "و": "w v o u oo ou au ow aw uu", "ہ": "h -", "ه": "h -", "ھ": "h -", "ی": "y i ee e ai ay ey ei",
    "ے": "e ay ai ey a", "ئ": "i e y -", "ء": "-", "ؤ": "o u w -",
}
_SOUNDS_FIRST = {"ا": "a aa i u e o", "ی": "y i e", "و": "w v o u"}
_SOUNDS_LAST = {"ہ": "a ah e h -", "ه": "a ah e h -", "ی": "i ee y ey ie ai"}
_ASPIRATED = set("بپتٹدڈکگجچڑ")  # may be followed by 'h' in Roman: 'dh' in Chaudhry
_URDU_LETTER = re.compile(r"[\u0600-\u06FF]")


def _is_urdu(word: str) -> bool:
    return bool(_URDU_LETTER.search(word))


@lru_cache(maxsize=2048)
def _sound_pattern(urdu: str) -> Optional["re.Pattern[str]"]:
    """Regex of the Roman spellings of an Urdu word. Urdu does not write short vowels, so one may
    come between letters (never after the last one; a long vowel is written, so 'Mahmood' is not
    'محمد'); a single Roman consonant may be doubled."""
    if len(urdu) < 2 or any(ch not in _SOUNDS for ch in urdu):
        return None
    parts = []
    for i, ch in enumerate(urdu):
        place = _SOUNDS_FIRST if i == 0 else _SOUNDS_LAST if i == len(urdu) - 1 else {}
        alts = ["" if s == "-" else s + s + "?" if len(s) == 1 and s not in "aeiou" else s
                for s in place.get(ch, _SOUNDS[ch]).split()]
        parts.append(("[aeiou]?" if i else "") + "(?:" + "|".join(alts) + ")" + ("h?" if ch in _ASPIRATED else ""))
    return re.compile("".join(parts))


@lru_cache(maxsize=8192)
def _sounds_same(a: str, b: str) -> bool:
    """Is one word the other written in the other script ('علوی' and 'Alvi', 'بھٹی' and 'Bhatti')?"""
    if _is_urdu(a) == _is_urdu(b):
        return a == b
    urdu, roman = (a, b) if _is_urdu(a) else (b, a)
    roman = roman.lower()
    if len(roman) < 3 or not (roman.isascii() and roman.isalpha()):
        return False
    pattern = _sound_pattern(urdu)
    return bool(pattern and pattern.fullmatch(roman))


# Command words, never a name said in the other script ('کا', 'batao', 'rupay').
_NOT_NAMES = (_NAME_STOP | _GENERAL | _FILLER_WORDS | _PRONOUNS | _MONEY | _WORTH | _KHATA_WORDS | _CREDIT_WORDS
              | _NEGATION | _QUESTION | _FUTURE | _RETURN_WORDS | _ARRIVAL | _GAVE_WORDS | _WALLET_WORDS
              | set(_NUMBER_WORDS) | set(_UNIT_OF))


def _person_scores(words: Set[str], phones: Set[str], records: List[Dict[str, Any]]) -> List[Tuple[int, Dict[str, Any]]]:
    """How strongly the words name each record (records not named at all are left out).

    A full phone number scores 1000, the full name 100+, otherwise the number of name words said
    (role words such as 'Cashier' or 'Traders' alone do not count). A name word counts when it is
    said in either script: 'علوی' for a customer saved as 'Alvi'.
    """
    other_script = {True: [w for w in words if not _is_urdu(w) and w not in _NOT_NAMES],
                    False: [w for w in words if _is_urdu(w) and w not in _NOT_NAMES]}

    def said(t: str) -> bool:
        return t in words or any(_sounds_same(w, t) for w in other_script[_is_urdu(t)])

    scored: List[Tuple[int, Dict[str, Any]]] = []
    for r in records:
        toks = _name_tokens(r.get("name") or "")
        phone = _phone_digits(str(r.get("phone") or ""))
        if phone and phone in phones:
            score = 1000
        elif toks and all(said(t) for t in toks):
            score = 100 + len(toks)
        else:
            score = len({t for t in toks if t not in _ROLE_WORDS and t not in _WEAK_NAME_WORDS and said(t)})
        if score:
            scored.append((score, r))
    return scored


def _top_score(words: Set[str], phones: Set[str], records: List[Dict[str, Any]]) -> int:
    return max((s for s, _ in _person_scores(words, phones, records)), default=0)


def _match_person(words: Set[str], phones: Set[str],
                  records: List[Dict[str, Any]]) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    """(the one record named, []) or (None, the records that tie). Whole words only: 'Khalid' is not 'Ali'."""
    scored = _person_scores(words, phones, records)
    if not scored:
        return None, []
    top = max(s for s, _ in scored)
    best = [r for s, r in scored if s == top]
    return (best[0], []) if len(best) == 1 else (None, best)


def _name_split(tokens: List[str], record: Optional[Dict[str, Any]]) -> bool:
    """'Ali aur Raza ne 500 diye': the words of one customer's name ('Ali Raza') said as two people."""
    name = set(_name_tokens((record or {}).get("name") or ""))
    if len(name) < 2:
        return False
    pos = [i for i, t in enumerate(tokens) if _canon(t) in name]
    return len(pos) >= 2 and any(tokens[k] in _SPLIT_WORDS for k in range(min(pos), max(pos)))


def _people_words(tokens: List[str], products: List[Dict[str, Any]]) -> Set[str]:
    """Words that can name a person. A product said beside its quantity ('2 kilo chawal', 'anday 12') is the
    goods, not part of a name such as 'Ali Chawal Wala' or 'Rafiq Anday Wala'."""
    goods = set()
    for i, t in enumerate(tokens):
        if t.isalpha() and t not in _UNIT_OF and _match_products([t], products):
            near = tokens[max(0, i - 1):i] + tokens[i + 1:i + 2]
            if any(_numberish(x) or x in _UNIT_OF for x in near):
                goods.add(i)
    return {_canon(t) for i, t in enumerate(tokens) if t.isalpha() and i not in goods}


def _possessive_names(words: Set[str], records: List[Dict[str, Any]]) -> Set[str]:
    """'alis balance', 'Ali Razas khata': a name typed with an English possessive 's' and no apostrophe ("Ali's" is
    already split at the apostrophe). Only when the word without the 's' is part of a known name and the word
    itself is not, so 'Haris' stays Haris when both Hari and Haris are customers."""
    known = {t for r in records for t in _name_tokens(r.get("name") or "")}
    return {_canon(w[:-1]) for w in words
            if len(w) >= 4 and w.endswith("s") and w.isascii() and w not in known and _canon(w[:-1]) in known}


def _another_person(words: Set[str], best: Optional[Dict[str, Any]], records: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """'Bilal aur Ali Helper dono aaye', 'Ali aur Noor ne 500 diye': someone else named beside the one matched."""
    if not best:
        return None
    rest = words - set(_name_tokens(best.get("name") or ""))
    return next((r for _, r in _person_scores(rest, set(), records) if r.get("id") != best.get("id")), None)


def _one_at_a_time(intent: str, first: Dict[str, Any], second: Dict[str, Any]) -> Dict[str, Any]:
    return _result(intent, f"⚠️ ایک وقت میں ایک کا بولیں: '{first['name']}' اور '{second['name']}' دونوں کا نام آیا۔ "
                           f"(Say one person at a time: both '{first['name']}' and '{second['name']}' were named.)")


def _best_name_match(text: str, records: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Record whose name the text says (whole words; None when nothing or more than one matches)."""
    tokens = _tokens(_prep(text))
    return _match_person({_canon(t) for t in tokens if t.isalpha()}, {t for t in tokens if _phone_digits(t)}, records)[0]


def _name_from_tokens(raw: List[str]) -> str:
    """The name among command words: ['naya', 'customer', 'Bilal', 'Ahmed', 'add', 'karo'] -> 'Bilal Ahmed'."""
    lower = [w.lower() for w in raw]
    in_numbers = {i for _, s, e in _number_runs(lower) for i in range(s, e + 1)}
    keep = [w for i, (w, lw) in enumerate(zip(raw, lower))
            if lw.isalpha() and i not in in_numbers and lw not in _FILLER_WORDS and lw not in _UNIT_OF
            and lw not in _MONEY and lw not in _MULTIPLIERS]
    return " ".join(keep).strip()


def _name_from_command(text: str) -> str:
    """The name in a command such as 'naya customer Bilal Ahmed add karo 0312...' -> 'Bilal Ahmed'."""
    return _name_from_tokens(_TOKEN.findall(_prep(text)))


# A customer's details said by voice: "naya customer Usman Ghani number 0300... pata Main Bazar purana udhaar 1500
# limit 5000 zamindar". The app adds the answer to a question with the question's word in front ("... number
# 0300...", "... pata Main Bazar", "... purana udhaar 1500"), so the same words read a sentence and its answers.
_ADDRESS_LABELS = set("pata patta address adress addres mohalla muhalla mohallah پتہ پتا ایڈریس محلہ".split())
_OPENING_LABELS = set("udhaar udhar ادھار baqaya bakaya baqaaya بقایا بقایہ opening balance".split())
_OPENING_MODIFIERS = set("purana purani puraana pehle pehla pehlay pichla pichhla پرانا پرانی پہلے پچھلا".split())
_LIMIT_LABELS = set("limit limt hadd حد لمٹ لیمٹ".split())
_NAME_LABELS = set("naam name named called نام".split())
_SKIP_WORDS = set("nahi nahin nhi nahee naheen nai no none skip koi نہیں نہی نئیں کوئی".split())  # nai, نئیں: Punjabi
_LIMIT_OFF = set("khatam hata hatao hatado remove ختم ہٹا ہٹاؤ".split())  # "limit khatam kar do": no limit
_CUSTOMER_NOUNS = set("customer customers costumer gahak gaahak grahak کسٹمر گاہک".split())
_KIND_WORDS = {"farmer": "zamindar zamindaar zamidar kisan kissan farmer زمیندار کسان",
               "merchant": "dukandar dukaandar merchant shopkeeper دکاندار",
               "wholesaler": "wholesaler wholesale thok تھوک ہولسیلر"}
_KIND_OF = {w: kind for kind, words in _KIND_WORDS.items() for w in words.split()}
_KIND_LABEL = {"regular": "عام گاہک", "merchant": "دکاندار", "farmer": "زمیندار", "wholesaler": "ہول سیلر"}
# Words around an address that are not part of it ("pata Main Bazar hai", "pata Main Bazar likh do")
_ADDRESS_EDGE = set("hai he ہے ka ki ke کا کی کے likh likho likhdo do kar karo kardo shamil add save rehta rehti "
                    "rehte رہتا رہتی رہتے".split())
_NOT_A_NAME = (_CUSTOMER_NOUNS | _SKIP_WORDS | _ADDRESS_LABELS | _OPENING_LABELS | _OPENING_MODIFIERS | _LIMIT_LABELS
               | _NAME_LABELS | _LIMIT_OFF | set(_KIND_OF) | _PRONOUNS | set("ہول سیلر rehta rehti rehte".split()))
_NEW_ADJ = set("naya nayi naye new nawan nawi navaan nawaan navan navi نیا نئی نئے نواں نویں نوی نیو".split())  # نیو: English "new" heard in Urdu script
_KHATA_NOUNS = set("khata khaata account کھاتہ کھاتا".split())
_OPEN_WORDS = set("kholo khol kholna kholdo open کھولو کھول".split())
_ADD_WORDS = set("add shamil register banao bana banana darj create daalo dalo شامل بناؤ بنا درج ایڈ اڈ".split())
# "نیا کسٹمر ایڈ کرو", "نیا گاہک بناؤ": the command's own words are never the new customer's name (build 7 phone)
_NOT_A_NAME |= _ADD_WORDS | _OPEN_WORDS | _NEW_ADJ | _KHATA_NOUNS | set("for a an the of with please plz".split())  # "open a new account for Usman"


def _says_new_customer(tokens: List[str], someone_known: bool = False) -> bool:
    """'naya customer ...', 'customer add karo ...', 'Usman ko customer bana do'; and, when no known customer is
    named, 'Usman ka khata kholo' / 'open account for Usman'. Never 'Ali ka naya number ...'."""
    labels = _PHONE_WORDS | _ADDRESS_LABELS | _LIMIT_LABELS
    for i, t in enumerate(tokens):
        if (t in _NEW_ADJ and i + 1 < len(tokens) and tokens[i + 1] not in labels
                and set(tokens[i + 1:i + 3]) & (_CUSTOMER_NOUNS | _KHATA_NOUNS)):
            return True
    words = set(tokens)
    if words & _CUSTOMER_NOUNS and words & _ADD_WORDS:
        return True
    return not someone_known and bool(words & _KHATA_NOUNS and words & (_OPEN_WORDS | _ADD_WORDS))


# Words that make a category said for a known customer a change ("Haji Rafiq ko zamindar likh do", "Khalid zamindar hai")
_CHANGE_WORDS = set("likh likho likhdo kar karo kardo badal badlo bana banao change update set hai ہے لکھ لکھو کر کرو "
                    "بدل بدلو بنا بناؤ".split())


def _changes_a_customer(cmd: "_Cmd", has_lines: bool) -> bool:
    """'Ali Raza ka number 0300... likh do', 'Noor Bibi ka pata Main Bazar hai', 'Ali ki limit 5000 kar do', 'Haji Rafiq
    ko zamindar likh do': a known customer named with a detail and its new value. Never a question ('Ali ka number kya
    hai'), a sale, a payment, goods, a new customer, or a supplier or employee who has that name."""
    tokens = cmd.tokens
    if has_lines or _says_new_customer(tokens, True) or cmd.says(_GAVE_WORDS | {"becho", "bech", "sell"}):
        return False
    pairs = set(zip(tokens, tokens[1:]))
    if (cmd.says(_QUESTION | _SHOW_WORDS | _ASK_WORDS) or (tokens and tokens[0] in _EN_QUESTION_START | {"کیا"})
            or pairs & {("how", "much"), ("how", "many")}):
        return False
    said = _customer_details(cmd.text)
    words = {_canon(t) for t in _tokens(_prep(said["name"]))}
    as_customer = _top_score(words, set(), cmd.customers)  # by name: a number said is the new one
    if not as_customer or as_customer < max(_top_score(words, set(), cmd.suppliers),
                                            _top_score(words, set(), cmd.employees)):
        return False
    return bool((said["phone"] and set(tokens) & _PHONE_WORDS) or said["address"] or said["credit_limit"] is not None
                or (said["type"] and cmd.says(_CHANGE_WORDS)))


def _trim_address(span: List[int], low: List[str], raw: List[str]) -> List[int]:
    tail = _ADDRESS_EDGE | _OPENING_MODIFIERS | _MONEY
    while span and (low[span[-1]] in tail or not raw[span[-1]][0].isalnum()):
        span = span[:-1]
    # "Do Darwaza": a leading "do" with more words after it is the place, not "likh do"
    while span and ((low[span[0]] in _ADDRESS_EDGE and not (low[span[0]] == "do" and len(span) > 1))
                    or not raw[span[0]][0].isalnum()):
        span = span[1:]
    return span


# A house number said in words: "ek sau ikasi bata do" / "ایک سو اکیاسی بٹا دو" / "181 by 2" -> "181/2" (15 Dec)
_SLASH_WORDS = set("bata batta by slash / بٹا بتا سلیش".split())
_HOUSE_WORDS = set("number nambar no. house makan makaan plot gali street مکان نمبر پلاٹ گلی".split())


def _tidy_address(address: str) -> str:
    """Spoken numbers in an address as digits, and "bata" / "by" between two numbers as "/". A number word on its
    own stays ("Teen Talwar", "Do Darwaza") unless it follows a house word ("gali number paanch") or a slash word."""
    words = address.split()
    low = [w.lower() for w in words]
    n = len(words)

    def counts(i: int, inside: bool) -> bool:
        t = low[i]
        if t in _STRICT_AMBIGUOUS:
            return False
        if t in _RUN_ONLY_MULTIPLIERS:
            return inside
        return t in _NUMBER_WORDS or t in _MULTIPLIERS or t.isdigit()

    out: List[str] = []
    numeric: List[bool] = []  # out[k] is a whole number
    i = 0
    while i < n:
        j = i
        while j < n and counts(j, j > i):
            j += 1
        span = low[i:j]
        if span and not all(t.isdigit() for t in span):
            runs = _number_runs(span) if len(span) > 1 else [(float(_NUMBER_WORDS.get(span[0], 0)), 0, 0)]
            before = low[i - 1] if i else ""
            spoken = (any(t in _MULTIPLIERS for t in span) or before in _HOUSE_WORDS
                      or (before in _SLASH_WORDS and numeric[-2:-1] == [True]))
            if spoken and len(runs) == 1 and runs[0][1:] == (0, len(span) - 1) and runs[0][0] == int(runs[0][0]) > 0:
                out.append(str(int(runs[0][0])))
                numeric.append(True)
                i = j
                continue
        if j > i:  # digits, or number words left as said
            for k in range(i, j):
                out.append(words[k])
                numeric.append(low[k].isdigit())
            i = j
            continue
        out.append(words[i])
        numeric.append(False)
        i += 1
    # "181 bata 2" -> "181/2"
    k = 1
    while k < len(out) - 1:
        if out[k].lower() in _SLASH_WORDS and numeric[k - 1] and numeric[k + 1]:
            out[k - 1:k + 2] = [f"{out[k - 1]}/{out[k + 1]}"]
            numeric[k - 1:k + 2] = [False]
        else:
            k += 1
    return " ".join(out)


def _customer_details(text: str) -> Dict[str, Any]:
    """A customer's name, phone, address, old udhaar, credit limit and category said in a command. None: not said;
    "" or 0.0: said as none ('number nahi', 'pata nahi', 'purana udhaar nahi', 'limit khatam')."""
    prepped = _prep(text)
    found = list(_TOKEN.finditer(prepped))
    raw = [m.group(0) for m in found]
    low = [w.lower() for w in raw]
    n = len(low)

    def at(i: int) -> str:
        return low[i] if 0 <= i < n else ""

    used: Set[int] = set()
    out: Dict[str, Any] = {"name": "", "phone": None, "address": None, "opening_balance": None,
                           "credit_limit": None, "type": None}
    # Phone: the number, with 'phone number' said before it; or 'number nahi'
    phone_at = next((i for i, t in enumerate(low) if _phone_digits(t)), None)
    if phone_at is not None:
        out["phone"] = _phone_digits(low[phone_at])
        j = phone_at
        while j >= 0 and (j == phone_at or low[j] in _PHONE_WORDS):
            used.add(j)
            j -= 1
    else:
        skip = next((i for i, t in enumerate(low) if t in _PHONE_WORDS and at(i + 1) in _SKIP_WORDS), None)
        if skip is not None:
            out["phone"] = ""
            used.update((skip, skip + 1))
    # Category
    for i, t in enumerate(low):
        kind = _KIND_OF.get(t) or ("wholesaler" if t == "ہول" and at(i + 1) == "سیلر" else None)
        if kind:
            out["type"] = out["type"] or kind
            used.update((i, i + 1) if t == "ہول" else (i,))
    runs = _number_runs(low)
    run_start = {e: s for _, s, e in runs}
    # Address: the words after 'pata' up to the next detail ('gali number 4' stays: no phone number follows 'number')
    a = next((i for i, t in enumerate(low) if t in _ADDRESS_LABELS), None)
    if a is not None:
        used.add(a)
        stop = next((j for j in range(a + 1, n)
                     if j in used or low[j] in _OPENING_LABELS | _LIMIT_LABELS | _NAME_LABELS
                     or (low[j] in _PHONE_WORDS and at(j + 1) in _SKIP_WORDS)), n)
        span = _trim_address(list(range(a + 1, stop)), low, raw)
        # "pata Main Bazar 1500 udhaar": an amount said just before the label with none after it is the udhaar
        if (span and stop < n and low[stop] in _OPENING_LABELS | _LIMIT_LABELS and span[-1] in run_start
                and not any(stop < s <= stop + 3 for _, s, _ in runs)):
            span = _trim_address([i for i in span if i < run_start[span[-1]]], low, raw)
        used.update(span)
        if span:
            plain = all(low[i] in _SKIP_WORDS | _ADDRESS_EDGE for i in span)
            out["address"] = "" if plain else _tidy_address(prepped[found[span[0]].start():found[span[-1]].end()])
    # Old udhaar and limit: each amount goes to the nearest label (a label before it first, then the limit)
    labels = [(i, "credit_limit" if t in _LIMIT_LABELS else "opening_balance") for i, t in enumerate(low)
              if t in _LIMIT_LABELS | _OPENING_LABELS and i not in used]
    free = [(v, s, e) for v, s, e in runs if not used & set(range(s, e + 1))]
    pairs = sorted((s - i if i < s else i - e, i > e, field != "credit_limit", r, k)
                   for r, (v, s, e) in enumerate(free) for k, (i, field) in enumerate(labels)
                   if (i < s and s - i <= 3) or (i > e and i - e <= 3))
    taken_runs: Set[int] = set()
    taken_labels: Set[int] = set()
    for _, _, _, r, k in pairs:
        field = labels[k][1]
        if r in taken_runs or k in taken_labels or out[field] is not None:
            continue
        v, s, e = free[r]
        out[field] = float(v)
        taken_runs.add(r)
        taken_labels.add(k)
        used.update(range(s, e + 1))
    for k, (i, field) in enumerate(labels):
        after = low[i + 1:i + 3]
        if k not in taken_labels and out[field] is None and (
                set(after) & _SKIP_WORDS or (field == "credit_limit" and set(after) & _LIMIT_OFF)):
            out[field] = 0.0
            used.update(j for j in range(i + 1, min(n, i + 3)) if low[j] in _SKIP_WORDS | _LIMIT_OFF)
        used.add(i)
    # Name: after 'naam' / 'named' when said there, otherwise the words left over
    named = next((i for i, t in enumerate(low) if t in _NAME_LABELS), None)
    name = ""
    if named is not None:
        after_label = []
        for j in range(named + 1, n):
            if j in used:
                break
            after_label.append(j)
        name = _name_from_tokens([raw[j] for j in after_label if low[j] not in _NOT_A_NAME])
    if len(name) < 2:  # a lone Urdu letter is never a name: "number 300ز" (speech recognition) leaves 'ز'
        name = _name_from_tokens([raw[j] for j in range(n) if j not in used and low[j] not in _NOT_A_NAME
                                  and not (len(raw[j]) == 1 and _is_urdu(raw[j]))])
    out["name"] = name
    return out


def _phone_owner(phone: str, customers: List[Dict[str, Any]], skip_id: Optional[str] = None) -> Optional[str]:
    """Another customer who already has this phone number."""
    if not phone:
        return None
    return next((c["name"] for c in customers
                 if c.get("id") != skip_id and _phone_digits(str(c.get("phone") or "")) == phone), None)


# ---------------------------------------------------------------------------
# Speech to text (server fallback; the app normally recognises speech on the phone)
# ---------------------------------------------------------------------------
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


_DIGIT_MULTIPLIERS = [
    # Speech-to-text writes "پانچ سو" as "5 سو" or even "5 س"; "5 hazar" likewise.
    (re.compile(r"(\d+(?:\.\d+)?)\s*(?:سو|س|sau|so)(?![^\W\d_])", re.IGNORECASE), 100),
    (re.compile(r"(\d+(?:\.\d+)?)\s*(?:ہزار|hazar|hazaar|hazār)(?![^\W\d_])", re.IGNORECASE), 1000),
]


def _expand_digit_multipliers(text: str) -> str:
    """'5 س کے چاول' -> '500 کے چاول'; '2 hazar' -> '2000'. Used only for the classifier's input:
    the entity rules read '2 hazar 5 sau' as one number (2500) themselves."""
    for pattern, mult in _DIGIT_MULTIPLIERS:
        text = pattern.sub(lambda m: f"{float(m.group(1)) * mult:g}", text)
    return text


# ---------------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------------
def _wallet(tokens: List[str]) -> str:
    words = set(tokens)
    pairs = set(zip(tokens, tokens[1:]))
    if words & {"jazzcash", "jazz"} or ("جاز", "کیش") in pairs:
        return "jazzcash"
    if words & {"easypaisa", "easypesa"} or ("easy", "paisa") in pairs or ("ایزی", "پیسہ") in pairs:
        return "easypaisa"
    if "nayapay" in words or ("naya", "pay") in pairs or ("نیا", "پے") in pairs:
        return "nayapay"
    if words & {"bank", "transfer", "online", "raast", "بینک", "راست"}:
        return "bank"
    return "cash"


class _Cmd:
    """One command, read once and shared by the intent handlers."""

    def __init__(self, text: str, user: Optional[Dict[str, Any]], execute: bool,
                 action_id: Optional[str], expected_plan: Optional[Dict[str, Any]]) -> None:
        self.text = text
        self.raw_tokens = _TOKEN.findall(_normalize_phones(text))
        self.tokens = [t.lower() for t in self.raw_tokens]
        self.words = {t for t in self.tokens if t.isalpha()}
        self.name_words = {_canon(t) for t in self.words}
        self.phones = {t for t in self.tokens if _phone_digits(t)}
        self.amount = _amount_from_tokens(self.tokens)
        self.wallet = _wallet(self.tokens)
        self.user = user or {}
        self.role = self.user.get("role", "owner")
        self.execute = execute
        self.client_id = f"voice_{action_id}" if action_id else None
        self.expected_plan = expected_plan
        self.can_answer: Set[str] = set()  # follow-up questions the app can answer (context["can_answer"])
        self.products: List[Dict[str, Any]] = []
        self.customers: List[Dict[str, Any]] = []
        self.employees: List[Dict[str, Any]] = []
        self.inactive_employees: List[Dict[str, Any]] = []
        self.suppliers: List[Dict[str, Any]] = []
        self.customer: Optional[Dict[str, Any]] = None
        self.customer_options: List[Dict[str, Any]] = []
        self.supplier: Optional[Dict[str, Any]] = None
        self.supplier_options: List[Dict[str, Any]] = []

    def says(self, vocab: Set[str]) -> bool:
        return bool(self.words & vocab) or any(t in vocab for t in self.tokens if not t.isalpha())

    def pair(self, first: Set[str], second: Set[str]) -> bool:
        """Two words said one after the other ('le gaya', 'stock mein')."""
        return any(a in first and b in second for a, b in zip(self.tokens, self.tokens[1:]))

    def wallet_said(self) -> bool:
        return bool(self.words & (_WALLET_WORDS - {"pay", "account", "paisa"})) or self.wallet != "cash"

    def _people_words(self) -> Set[str]:
        out: Set[str] = set()
        for r in self.customers + self.employees + self.inactive_employees:
            out.update(_name_tokens(r.get("name") or ""))
        return out

    def unknown_name(self) -> Optional[str]:
        """A word that sounds like a name ('Sajid ka balance', "Sajid's balance", 'balance of Sajid', 'Surf ka rate')
        when nothing matched. Never a known customer's or employee's name ('Ali ka 500 udhaar' with no product is not
        "'Ali' not found")."""
        known = self._people_words()
        toks = self.tokens
        for i, t in enumerate(toks):
            nxt = toks[i + 1] if i + 1 < len(toks) else ""
            owner = (nxt in _WORTH or (nxt in _APOSTROPHES and toks[i + 2:i + 3] == ["s"])
                     or (i >= 2 and toks[i - 1] == "of" and toks[i - 2] in _ASKED_OF))
            if (owner and t.isalpha() and t not in _GENERAL and t not in _NUMBER_WORDS and t not in _UNIT_OF
                    and t not in _MONEY and t not in _FILLER_WORDS and t not in _EN_DETERMINERS and _canon(t) not in known):
                return self.raw_tokens[i]
        return None

    def _name_like(self, t: str) -> bool:
        return (t.isalpha() and len(t) >= 2 and t not in _GENERAL and t not in _FILLER_WORDS and t not in _NAME_STOP
                and t not in _PRONOUNS and t not in _NUMBER_WORDS and t not in _UNIT_OF and t not in _MONEY
                and not _match_products([t], self.products))

    def named_buyer(self) -> Optional[str]:
        """The name before 'ko' in 'Tariq ko 2 kilo cheeni do' (None when no name is said)."""
        for i, t in enumerate(self.tokens):
            if t not in _TO_WORDS:
                continue
            j = i - 1
            while j >= 0 and self._name_like(self.tokens[j]):
                j -= 1
            if j + 1 < i:
                return " ".join(self.raw_tokens[j + 1:i])
        return None


def _result(intent: str, reply: str = "", entities: Optional[Dict[str, Any]] = None, **extra: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "intent": intent, "entities": entities if entities is not None else {}, "reply": reply,
        "needs_confirmation": False, "confirm_message": None, "whatsapp_url": None, "phone_url": None,
        "follow_up_prompt": None, "plan": None,
    }
    out.update(extra)
    return out


def _ask_which(intent: str, options: List[Dict[str, Any]], entities: Optional[Dict[str, Any]] = None,
               prompt: Optional[str] = "ASK_NAME") -> Dict[str, Any]:
    names = " / ".join(o.get("name", "") for o in options[:6])
    return _result(intent, f"❓ کون سا؟ {names} (Which one: {names}? Please say the full name.)",
                   entities or {}, follow_up_prompt=prompt)


async def _finish(cmd: _Cmd, intent: str, entities: Dict[str, Any], confirm_message: str, plan: Dict[str, Any],
                  write: Callable[[], Awaitable[Tuple[str, Optional[Dict[str, Any]]]]]) -> Dict[str, Any]:
    """Proposes the change or, once confirmed, carries out exactly the plan that was shown."""
    if not cmd.execute:
        if intent in _SAVED_TODAY and _entry_day(cmd)[1]:  # "kal Ali ko 2 kilo cheeni di thi"
            confirm_message += _TODAY_NOTE
        return _result(intent, confirm_message + _CONFIRM_SUFFIX, entities, needs_confirmation=True,
                       confirm_message=confirm_message, plan=plan)
    if cmd.expected_plan is not None and plan != cmd.expected_plan:
        raise VoiceActionChanged()
    reply, saved = await write()
    return _result(intent, reply, saved if saved is not None else entities, done=True)


def _too_large(intent: str, amount: float, entities: Dict[str, Any]) -> Dict[str, Any]:
    return _result(intent, f"⚠️ {_rs(amount)} بہت بڑی رقم ہے، یہ آواز سے درج نہیں ہو گی۔ رقم چیک کریں یا اسکرین استعمال کریں۔ "
                           f"({_rs(amount)} is too large to record by voice. Check the amount or use the screen.)", entities)


async def _wallet_warning(wallet: str, amount: float) -> Tuple[bool, str]:
    """Like the manual expense screen: a payment larger than the wallet needs an explicit OK."""
    from app.services.cashbook_service import get_wallet_balances
    balance = float((await get_wallet_balances()).get(wallet, 0.0))
    if amount <= balance:
        return False, ""
    return True, (f" ⚠️ {wallet.upper()} میں صرف {_rs(balance)} ہیں، پھر بھی درج کریں؟ "
                  f"(Only {_rs(balance)} in the {wallet} wallet; record anyway?)")


def _today_month() -> str:
    return datetime.now(timezone(timedelta(hours=5))).strftime("%Y-%m")


async def _shop_name() -> str:
    shop_id = get_current_shop()
    shop = await get_database()["shops"].find_one({"_id": shop_id}) if shop_id else None
    return (shop or {}).get("name") or "Smart Khata"


# ---------------------------------------------------------------------------
# Intent handlers
# ---------------------------------------------------------------------------
async def _whatsapp_reminder(cmd: _Cmd) -> Dict[str, Any]:
    intent = "whatsapp_reminder"
    if cmd.customer_options:
        return _ask_which(intent, cmd.customer_options)
    c = cmd.customer
    if not c:
        return _result(intent, "❓ کسٹمر کا نام بتائیں جسے واٹس ایپ پر بقایہ کا میسج بھیجنا ہے۔")
    bal = float(c.get("balance_due", 0) or 0)
    phone = str(c.get("phone") or "")
    entities: Dict[str, Any] = {"person": c["name"], "phone": phone, "balance": bal}
    if bal <= 0:
        extra = f" (ایڈوانس: {_rs(-bal)})" if bal < 0 else ""
        return _result(intent, f"✅ {c['name']} کا کوئی بقایا نہیں{extra}۔ ({c['name']} owes nothing.)", entities)
    digits = _phone_digits(phone)
    if not digits:
        return _result(intent, f"⚠️ {c['name']} کا فون نمبر محفوظ نہیں۔ پہلے نمبر شامل کریں۔ (No phone number saved for {c['name']}.)", entities)
    msg_text = (f"*{await _shop_name()}*\n"
                f"محترم {c['name']} صاحب،\n"
                f"آپ کے کھاتے کا موجودہ بقایہ: *Rs. {bal:.0f}*\n"
                "برائے مہربانی بقایا رقم کی جلد ادائیگی فرما کر شکریہ کا موقع دیں۔\n"
                "_Smart Khata_")
    url = f"https://wa.me/92{digits[1:]}?text={urllib.parse.quote(msg_text)}"
    entities["whatsapp_url"] = url
    return _result(intent, f"📱 {c['name']} (بقایہ: Rs. {bal:.0f}) کا واٹس ایپ بل تیار ہے۔ بھیجنے کے لیے نیچے دیے گئے بٹن پر ٹیپ کریں۔",
                   entities, whatsapp_url=url)


async def _call_customer(cmd: _Cmd) -> Dict[str, Any]:
    intent = "call_customer"
    if cmd.customer_options:
        return _ask_which(intent, cmd.customer_options)
    c = cmd.customer
    if cmd.supplier and (not c or _top_score(cmd.name_words, cmd.phones, cmd.suppliers)
                         > _top_score(cmd.name_words, cmd.phones, cmd.customers)):
        c = cmd.supplier  # "Hamza Traders ka number kya hai": a supplier's phone
    elif not c and cmd.supplier_options:
        return _ask_which(intent, cmd.supplier_options)
    if not c:
        return _result(intent, "❓ کسٹمر کا نام بولیں جسے فون کرنا ہے۔ (مثال: 'Ali ko phone karo')")
    phone = str(c.get("phone") or "").strip()
    digits = re.sub(r"\D", "", phone)
    said = {_phone_digits(p) for p in cmd.phones}
    if said and _phone_digits(phone) not in said:  # "Ali ka number 03009998887 hai": a new number, not a call
        return _result(intent, (f"⚠️ {c['name']} کا محفوظ نمبر {phone or '—'} ہے۔ نمبر بدلنا ہو تو Khata سکرین پر کسٹمر میں "
                                f"تبدیل کریں۔ ({c['name']}'s saved number is {phone or 'not set'}; to change it, edit them on "
                                f"the Khata screen.)"), {"person": c["name"], "phone": phone})
    if len(digits) < 7:
        return _result(intent, f"⚠️ {c['name']} کا فون نمبر محفوظ نہیں۔ (No phone number saved for {c['name']}.)", {"person": c["name"]})
    url = f"tel:{digits}"
    return _result(intent, f"📞 {c['name']} ({phone}) کو کال ملانے کے لیے نیچے ٹیپ کریں۔",
                   {"person": c["name"], "phone": phone, "phone_url": url}, phone_url=url)


_WEEK_WORDS = set("hafte hafta week ہفتے ہفتہ".split())
_PHONE_WORDS = set("number nambar numbr nmbr phone fone mobile mobail contact نمبر فون موبائل".split())
_APOSTROPHES = {"'", "\u2019", "\u2018", "`"}  # "Sajid's", also with the curly apostrophe phone keyboards type
_ASKED_OF = _BALANCE_WORDS | _KHATA_WORDS | _PHONE_WORDS | {"amount"}  # "balance of Sajid", "number of Sajid"
_EN_DETERMINERS = set("the a an my our your his her their this that these those every each everyone everybody".split())
_YEAR_WORDS = set("saal sal year سال".split())
_DAY_WORDS = set("din dino dinon day days دن".split())
_AGO_WORDS = set("pehle pehlay pahle pehley qabl ago پہلے قبل".split())
_TARIKH = set("tarikh tareekh tarik tareek tarekh تاریخ".split())


def _latest_numbered_day(today, n: int):
    """'5 tarikh': the 5th of this month, or of the latest month that has had that day."""
    if not 1 <= n <= 31:
        return None
    if n <= today.day:
        return today.replace(day=n)
    end = today.replace(day=1) - timedelta(days=1)  # the last day of the month before
    while end.day < n:
        end = end.replace(day=1) - timedelta(days=1)
    return end.replace(day=n)


def _report_period(tokens: List[str]) -> Optional[Tuple[str, str, str, str, str]]:
    """'kal ki sale', 'is hafte', 'pichle mahine', 'June ki sale': (key, first day, last day, Urdu, English);
    None for today."""
    today = datetime.now(timezone(timedelta(hours=5))).date()
    words = set(tokens)
    pairs = list(zip(tokens, tokens[1:]))
    if any(a in _THIS_WORDS and b in _WEEK_WORDS for a, b in pairs):
        start = today - timedelta(days=today.weekday())
        return "this_week", start.isoformat(), today.isoformat(), "اس ہفتے", "This week"
    if any(a in _LAST_WORDS and b in _WEEK_WORDS for a, b in pairs):
        end = today - timedelta(days=today.weekday() + 1)
        return "last_week", (end - timedelta(days=6)).isoformat(), end.isoformat(), "پچھلے ہفتے", "Last week"
    month = _spoken_month(tokens)
    if month:
        year, m = int(month[:4]), int(month[5:7])
        first = today.replace(year=year, month=m, day=1)
        last = today if (year, m) == (today.year, today.month) else (
            first.replace(year=year + (m == 12), month=m % 12 + 1) - timedelta(days=1))
        ur, en = _month_label(month)
        return ("this_month" if last == today else "month"), first.isoformat(), last.isoformat(), ur, en
    if any(a in _THIS_WORDS and b in _YEAR_WORDS for a, b in pairs):
        return "this_year", today.replace(month=1, day=1).isoformat(), today.isoformat(), "اس سال", "This year"
    if any(a in _LAST_WORDS and b in _YEAR_WORDS for a, b in pairs):
        year = today.year - 1
        return ("last_year", today.replace(year=year, month=1, day=1).isoformat(),
                today.replace(year=year, month=12, day=31).isoformat(), "پچھلے سال", "Last year")
    for value, s, e in _number_runs(tokens):  # "2 din pehle", "pichle 7 din", "last 7 days", "5 tarikh"
        nxt = tokens[e + 1] if e + 1 < len(tokens) else ""
        after = tokens[e + 2] if e + 2 < len(tokens) else ""
        n = int(value)
        if nxt in _TARIKH and value == n:
            day = _latest_numbered_day(today, n)
            if day:
                return "date", day.isoformat(), day.isoformat(), f"{n} تاریخ", f"{day:%d %B}"
            continue
        if nxt not in _DAY_WORDS or value != n or not 0 < n <= 366:
            continue
        if after in _AGO_WORDS:
            day = (today - timedelta(days=n)).isoformat()
            return "days_ago", day, day, f"{n} دن پہلے", f"{n} days ago"
        if s > 0 and tokens[s - 1] in _LAST_WORDS:
            return "last_days", (today - timedelta(days=n - 1)).isoformat(), today.isoformat(), f"پچھلے {n} دن", f"Last {n} days"
    if words & {"parson", "parso", "parsun", "parsoon", "پرسوں"}:
        day = (today - timedelta(days=2)).isoformat()
        return "day_before_yesterday", day, day, "پرسوں", "The day before yesterday"
    if words & {"kal", "کل", "yesterday"} and not words & {"aaj", "آج", "today"}:
        day = (today - timedelta(days=1)).isoformat()
        return "yesterday", day, day, "کل", "Yesterday"
    if words & _EXPENSE_WORDS:  # "aaj ka kharcha": today's expenses are in the full summary
        return "today", today.isoformat(), today.isoformat(), "آج", "Today"
    return None


async def _run_report(cmd: _Cmd) -> Dict[str, Any]:
    intent = "run_report"
    period = _report_period(cmd.tokens)
    if period:
        from app.services.cashbook_service import get_financial_summary
        key, start, end, ur, en = period
        try:
            s = await get_financial_summary(start, end)
        except Exception as ex:  # read-only
            return _result(intent, f"⚠️ رپورٹ دستیاب نہیں: {ex}")
        entities = {"period": key, "start_date": start, "end_date": end, "total_revenue": s["total_revenue"],
                    "gross_profit": s["gross_profit"], "total_expenses": s["total_expenses"], "net_profit": s["net_profit"]}
        return _result(intent, (f"📊 {ur} کا خلاصہ ({en}, {start} – {end}):\n• کل فروخت: Rs. {s['total_revenue']:.0f}\n"
                                f"• مجموعی منافع: Rs. {s['gross_profit']:.0f}\n• اخراجات: Rs. {s['total_expenses']:.0f}\n"
                                f"• خالص منافع: Rs. {s['net_profit']:.0f}"), entities)
    try:
        m = await get_dashboard_metrics()
    except Exception as ex:  # read-only: a report that cannot be built changes nothing
        return _result(intent, f"⚠️ رپورٹ دستیاب نہیں: {ex}")
    rev, prof, orders = m.get("today_revenue", 0.0), m.get("today_profit", 0.0), m.get("order_count", 0)
    cash, pending = m.get("cash_collected", 0.0), m.get("pending_khata_total", 0.0)
    entities = {"today_revenue": rev, "today_profit": prof, "order_count": orders,
                "cash_collected": cash, "pending_khata_total": pending}
    return _result(intent, (f"📊 آج کا کاروباری خلاصہ:\n• کل فروخت: Rs. {rev:.0f} (آرڈرز: {orders})\n"
                            f"• تخمینی منافع: Rs. {prof:.0f}\n• کیش وصولی: Rs. {cash:.0f}\n"
                            f"• مارکیٹ میں بقایہ: Rs. {pending:.0f}"), entities)


async def _supplier_payment(cmd: _Cmd) -> Dict[str, Any]:
    intent = "supplier_payment"
    from app.models.schemas import SupplierPaymentCreate
    from app.services.inventory_service import get_suppliers, pay_supplier
    supplier, options = _match_person(cmd.name_words, cmd.phones, await get_suppliers())
    name = supplier["name"] if supplier else _name_from_command(cmd.text)
    owed = float((supplier or {}).get("balance_owed") or 0)
    amount = cmd.amount
    entities = {"supplier": name, "supplier_id": (supplier or {}).get("id"), "amount": amount, "payment_method": cmd.wallet}
    if cmd.words & {"ne", "نے"} and not cmd.words & _TO_WORDS:
        return _result(intent, f"⚠️ یہ سپلائر سے پیسے ملنے کی بات لگتی ہے۔ آواز سے صرف سپلائر کو ادائیگی درج ہوتی ہے، "
                               f"جیسے '{name or 'Hamza'} ko 5000 diye'۔ (This sounds like money from the supplier; voice "
                               f"records only payments to a supplier.)", entities)
    several = _one_amount_only(intent, cmd, entities)
    if several:
        return several
    if options:
        return _ask_which(intent, options, entities)
    if not supplier:
        return _result(intent, (f"⚠️ سپلائر '{name}' نہیں ملا۔ پہلے Suppliers میں شامل کریں یا نام دوبارہ بولیں۔"
                                if name else "⚠️ کس سپلائر کو ادائیگی کرنی ہے؟ (Which supplier?)"), entities)
    if amount <= 0:
        return _result(intent, f"{name} کو کتنے پیسے دینے ہیں؟ (بقایا: Rs. {owed:.0f})", entities, follow_up_prompt="ASK_AMOUNT")
    if amount > owed:
        return _result(intent, f"⚠️ {name} کا بقایا صرف Rs. {owed:.0f} ہے، {_rs(amount)} ادا نہیں ہو سکتے۔", entities)
    confirm = f"سپلائر '{name}' کو {_rs(amount)} ({cmd.wallet.upper()}) ادا کریں؟ (بقایا: Rs. {owed:.0f})"
    plan = {"supplier_id": supplier["id"], "amount": amount, "wallet": cmd.wallet}

    async def write():
        res = await pay_supplier(supplier["id"], SupplierPaymentCreate(
            amount=amount, wallet=cmd.wallet, note="Voice AI", client_id=cmd.client_id))
        return (f"✅ سپلائر '{name}' کو {_rs(amount)} ادا ہو گئے۔ نیا بقایا: "
                f"Rs. {float(res.get('new_balance_owed') or 0):.0f}"), None

    return await _finish(cmd, intent, entities, confirm, plan, write)


async def _add_expense(cmd: _Cmd) -> Dict[str, Any]:
    intent = "add_expense"
    category = _expense_category(cmd.words)
    amount = cmd.amount
    entities = {"amount": amount, "category": category, "payment_method": cmd.wallet}
    several = _one_amount_only(intent, cmd, entities)
    if several:
        return several
    if amount <= 0:
        return _result(intent, "براہ کرم خرچ کی رقم بتائیں۔ (How much was the expense?)", entities, follow_up_prompt="ASK_AMOUNT")
    if amount > MAX_VOICE_AMOUNT:
        return _too_large(intent, amount, entities)
    override, warning = await _wallet_warning(cmd.wallet, amount)
    day, said = _entry_day(cmd)
    confirm = (f"{_rs(amount)} کا خرچ '{category.upper()}' میں{_dated(day)} ریکارڈ کریں؟{warning}"
               + (_SAY_THE_DAY if said and not day else ""))
    plan = {"category": category, "amount": amount, "wallet": cmd.wallet, "override": override}
    if day:
        plan["date"] = entities["date"] = day

    async def write():
        from app.services.cashbook_service import create_expense
        await create_expense(ExpenseCreate(category=category, amount=amount, payment_method=cmd.wallet,
                                           note=f"Voice AI: {cmd.text}", override=override, client_id=cmd.client_id,
                                           date=_stamp_on(day) if day else None),
                             check_balance=True)
        return f"✅ {_rs(amount)} کا خرچ '{category.upper()}' میں کامیابی سے درج کیا گیا۔", None

    return await _finish(cmd, intent, entities, confirm, plan, write)


async def _calculate_change(cmd: _Cmd) -> Dict[str, Any]:
    intent = "calculate_change"
    runs = _number_runs(cmd.tokens)
    note = bill = None
    untagged = []
    for value, s, e in runs:
        after = [t for t in cmd.tokens[e + 1:e + 4] if t not in _WORTH and t not in _MONEY][:1]
        nxt = after[0] if after else ""
        prev = cmd.tokens[s - 1] if s > 0 else ""
        if (nxt in _NOTE_WORDS or prev in _NOTE_WORDS or nxt in _GAVE_WORDS) and note is None:
            note = value
        elif (nxt in _BILL_WORDS or prev in _BILL_WORDS) and bill is None:
            bill = value
        else:
            untagged.append(value)
    if note is None and bill is None and len(untagged) >= 2:
        note, bill = max(untagged[0], untagged[1]), min(untagged[0], untagged[1])
    elif note is None and untagged:
        note = untagged[0]
    elif bill is None and untagged:
        bill = untagged[0]
    if note is None or bill is None:
        return _result(intent, "❓ نوٹ اور بل کی رقم بولیں (مثال: '1000 کا نوٹ دیا اور 350 کا بل بنا')")
    change, due = max(0.0, note - bill), max(0.0, bill - note)
    entities = {"tendered": note, "bill": bill, "change": change, "still_due": due}
    if due > 0:
        reply = (f"⚠️ بل نوٹ سے زیادہ ہے: کسٹمر سے {_rs(due)} مزید لیں۔ (نوٹ: {_rs(note)} - بل: {_rs(bill)}) "
                 f"(The bill is more than the note: collect {_rs(due)} more.)")
    elif change > 0:
        reply = f"💵 کسٹمر کو {_rs(change)} بقایا واپس کریں۔ (نوٹ: {_rs(note)} - بل: {_rs(bill)})"
    else:
        reply = "✅ پورے پیسے، کوئی بقایا نہیں۔ (Exact amount, no change.)"
    return _result(intent, reply, entities)


def _from_person(tokens: List[str]) -> bool:
    """'Ali ne' / 'Ali se': the money came from someone. 'cash se' / 'JazzCash se' only says how it was paid."""
    return any(t in _FROM_PERSON and not (i and tokens[i - 1] in _WALLET_WORDS) for i, t in enumerate(tokens))


def _balance_text(bal: float) -> str:
    """A khata balance as said to the user: never a negative due ('Rs. -750' is an advance of Rs. 750)."""
    if bal >= 0.5:
        return f"بقایہ {_rs(bal)}"
    if bal <= -0.5:
        return f"ایڈوانس {_rs(-bal)}"
    return "کوئی بقایہ نہیں"


def _after_payment(name: str, bal: float, amount: float) -> str:
    """What the khata will show once the payment is saved, so an overpayment is never silent."""
    due = max(0.0, bal)
    if due < 0.5:
        total = max(0.0, -bal) + amount
        return (f" {name} کا کوئی بقایہ نہیں، یہ پوری رقم ایڈوانس میں جمع ہو گی (کل ایڈوانس {_rs(total)})۔"
                f" ({name} owes nothing; all of it is kept as an advance, {_rs(total)} in all.)")
    if amount > due + 0.005:
        return (f" بقایہ صرف {_rs(due)} ہے، باقی {_rs(amount - due)} ایڈوانس میں جمع ہو گا۔"
                f" ({name} owes only {_rs(due)}; {_rs(amount - due)} will be kept as an advance.)")
    left = due - amount
    if left >= 0.5:
        return f" باقی بقایہ: {_rs(left)}۔ (Still due: {_rs(left)}.)"
    return " پورا بقایہ ادا ہو جائے گا۔ (This clears the khata.)"


def _paid_out(intent: str, cmd: _Cmd, name: str, amount: float, entities: Dict[str, Any]) -> Dict[str, Any]:
    """'Ali ko 750 do' / 'Ali ko 750 cash se diye': money going from the shop to someone. Voice records
    only money received, so nothing is saved; a customer's advance is named so the user sees it is still there."""
    c = cmd.customer
    advance = max(0.0, -float(c.get("balance_due", 0) or 0)) if c else 0.0
    rs = f" {_rs(amount)}" if amount > 0 else " پیسے"
    rs_en = f" {_rs(amount)}" if amount > 0 else " money"
    adv = adv_en = ""
    if advance >= 0.5:
        entities = dict(entities, advance=advance)
        adv = f" {name} کا ایڈوانس {_rs(advance)} ہے؛ ایڈوانس کی واپسی ابھی ایپ میں درج نہیں ہوتی۔"
        adv_en = f" {name} has an advance of {_rs(advance)}; giving an advance back is not recorded in the app yet."
    return _result(intent, f"⚠️ یہ دکان سے {name} کو{rs} دینے کی بات لگتی ہے، یہ وصولی نہیں۔{adv} "
                           f"آواز سے صرف وصولی درج ہوتی ہے، جیسے '{name} ne 500 diye'۔ "
                           f"(This sounds like the shop giving{rs_en} to {name}, not money received.{adv_en} "
                           f"Voice records only money received, e.g. '{name} ne 500 diye'.)", entities)


async def _record_payment(cmd: _Cmd) -> Dict[str, Any]:
    intent = "record_payment"
    c, amount = cmd.customer, cmd.amount
    name = c["name"] if c else "Customer"
    entities: Dict[str, Any] = {"person": name, "amount": amount, "payment_method": cmd.wallet}
    # "Ali ne udhaar ke 500 diye" / "udhaar wapas kiya" / "udhaar chuka diya": paying the khata back.
    # Not when goods are named, taken ("udhaar liya") or given to someone ("Ali ko").
    repaying = (_from_person(cmd.tokens) and not cmd.words & _TO_WORDS and not cmd.words & _GOODS_WORDS
                and not cmd.words & _TOOK_WORDS and bool(cmd.words & (_GAVE_WORDS | _RETURN_WORDS | _REPAY_WORDS))
                and not _line_items(cmd.tokens, cmd.products).lines)
    if cmd.says(_RETURN_WORDS) and not repaying:
        return _result(intent, "↩️ واپسی یا ریفنڈ آواز سے درج نہیں ہوتا۔ آرڈر کی سکرین سے Return کریں۔ "
                               "(Returns and refunds are recorded from the order screen.)", entities)
    off = _taken_off(cmd.tokens)
    if off > 0:  # "Ali ka 200 maaf kar do": a khata is never lowered without money coming in
        pay = f"{(amount if amount > 0 else off):g}"
        who = name if c else (cmd.named_buyer() or "Ali")
        return _result(intent, f"⚠️ کھاتے میں سے رقم معاف کرنا آواز سے درج نہیں ہوتا۔ اگر {who} نے پیسے دیے ہیں تو بولیں "
                               f"'{who} ne {pay} diye'۔ (Writing off part of a khata is not recorded by voice. If {who} "
                               f"paid, say '{who} ne {pay} diye'.)", dict(entities, written_off=off))
    if (cmd.words & _TO_WORDS or (c and _shop_paid(cmd.tokens, c))) and not _from_person(cmd.tokens):
        return _paid_out(intent, cmd, name if c else (cmd.named_buyer() or name), amount, entities)
    if cmd.words & {"udhaar", "udhar", "ادھار"} and not repaying:
        return _result(intent, "⚠️ یہ ادھار لگتا ہے، وصولی نہیں۔ ادھار سیل کے لیے پروڈکٹ اور مقدار بولیں۔ "
                               "(This sounds like credit, not a payment received.)", entities)
    several = _one_amount_only(intent, cmd, entities)
    if several:
        return several
    if cmd.customer_options:
        return _ask_which(intent, cmd.customer_options, entities)
    if not c:
        entities["customer_found"] = False
        return _result(intent, (f"⚠️ سسٹم میں اس نام کا کوئی کسٹمر نہیں ملا۔ Rs. {amount:.0f} کی وصولی درج کرنے کے لیے "
                                "پہلے نیا کسٹمر شامل کریں یا صحیح رجسٹرڈ نام بولیں۔"), entities)
    if _name_split(cmd.tokens, c):
        return _one_person_only(intent, c)
    other = _another_person(cmd.name_words, c, cmd.customers)
    if other:
        return _one_at_a_time(intent, c, other)
    if _pays_whole_khata(cmd):  # "Ali ne poora hisaab chuka diya": the balance is the amount
        due = round(float(c.get("balance_due", 0) or 0), 2)
        if due < 0.5:
            return _result(intent, f"✅ {name} کا کوئی بقایہ نہیں، ادا کرنے کو کچھ نہیں۔ ({name} owes nothing.)", entities)
        amount = entities["amount"] = due
    if amount <= 0:
        return _result(intent, f"{name} نے کتنے پیسے دیے؟ (How much did {name} pay?)", entities, follow_up_prompt="ASK_AMOUNT")
    if amount > MAX_VOICE_AMOUNT:
        return _too_large(intent, amount, entities)
    day, said = _entry_day(cmd)
    confirm = (f"{name} سے {_rs(amount)} کی ادائیگی ({cmd.wallet.upper()}){_dated(day)} ریکارڈ کریں؟"
               + _after_payment(name, float(c.get("balance_due", 0) or 0), amount)
               + (_SAY_THE_DAY if said and not day else ""))
    plan = {"customer_id": c["id"], "amount": amount, "wallet": cmd.wallet}
    if day:
        plan["date"] = entities["date"] = day

    async def write():
        res = await record_customer_payment(CustomerPayment(customer_id=c["id"], amount=amount, payment_method=cmd.wallet,
                                                            note=f"Voice AI: {cmd.text}", client_id=cmd.client_id,
                                                            date=_stamp_on(day) if day else None))
        return (f"✅ {_rs(amount)} کی ادائیگی {name} کے لیے {cmd.wallet.upper()} سے ریکارڈ کی گئی۔ "
                f"اب {_balance_text(float(res.get('new_balance_due', 0) or 0))}۔"), None

    return await _finish(cmd, intent, entities, confirm, plan, write)


async def _check_balance(cmd: _Cmd) -> Dict[str, Any]:
    intent = "check_balance"
    if cmd.customer_options:
        rows = "، ".join(f"{o['name']}: {_balance_text(float(o.get('balance_due', 0) or 0))}" for o in cmd.customer_options[:6])
        return _result(intent, f"❓ کون سا؟ {rows} (Which one? Please say the full name.)",
                       {"options": [o["name"] for o in cmd.customer_options]}, follow_up_prompt="ASK_NAME")
    c = cmd.customer
    if c:
        bal = float(c.get("balance_due", 0) or 0)
        entities: Dict[str, Any] = {"person": c["name"], "balance": bal}
        if bal <= -0.5:  # paid more than owed: the shop holds an advance (UC-04)
            entities["advance"] = -bal
            reply = (f"{c['name']} کا کوئی بقایہ نہیں، ان کا ایڈوانس {_rs(-bal)} جمع ہے۔ "
                     f"({c['name']} owes nothing and has an advance of {_rs(-bal)}.)")
        elif bal < 0.5:
            reply = f"{c['name']} کا کوئی بقایہ نہیں۔ ({c['name']} owes nothing.)"
        else:
            reply = f"{c['name']} کا کل بقایہ Rs. {bal:.0f} ہے۔"
        if cmd.words & _STATEMENT_WORDS or any(ph in cmd.text.lower() for ph in _STATEMENT_PHRASES):
            from app.services.customer_service import get_customer_statement
            month = _today_month()
            st = await get_customer_statement(c["id"], month)
            t = st["totals"]
            entities.update({"customer_id": c["id"], "statement_month": month})
            reply += (f" اس مہینے: خریداری Rs. {t['purchases']:.0f}، ادھار Rs. {t['debit']:.0f}، "
                      f"وصولی Rs. {t['payments']:.0f}۔ ({st['month_label']}: purchases Rs. {t['purchases']:.0f}, "
                      f"on credit Rs. {t['debit']:.0f}, paid Rs. {t['payments']:.0f})")
        return _result(intent, reply, entities)
    if cmd.supplier_options:
        return _ask_which(intent, cmd.supplier_options)
    if cmd.supplier:  # "Hamza Traders ka kitna dena hai": what the shop owes a supplier
        s = cmd.supplier
        owed = float(s.get("balance_owed") or 0)
        if owed >= 0.5:
            reply = f"سپلائر {s['name']} کو Rs. {owed:.0f} دینے ہیں۔ (You owe supplier {s['name']} Rs. {owed:.0f}.)"
        else:
            reply = f"سپلائر {s['name']} کا کوئی بقایا نہیں۔ (Nothing is owed to supplier {s['name']}.)"
        return _result(intent, reply, {"supplier": s["name"], "balance_owed": owed})
    if _asks_what_shop_owes(cmd):  # "mujhe kitna dena hai", "how much do I owe": the suppliers, not the customers
        owed = sorted(((s["name"], float(s.get("balance_owed") or 0)) for s in cmd.suppliers), key=lambda x: -x[1])
        total_owed = sum(max(0.0, o) for _, o in owed)
        reply, english = f"تمام سپلائرز کو کل {_rs(total_owed)} دینے ہیں۔", f"You owe your suppliers {_rs(total_owed)} in all"
        top = [(n, o) for n, o in owed if o >= 0.5][:3]
        if top:
            reply += " سب سے زیادہ: " + "، ".join(f"{n} {_rs(o)}" for n, o in top) + "۔"
            english += ". Most: " + ", ".join(f"{n} {_rs(o)}" for n, o in top)
        return _result(intent, f"{reply} ({english}.)", {"total_owed_to_suppliers": total_owed})
    unknown = cmd.unknown_name()
    if unknown:
        return _result(intent, f"⚠️ '{unknown}' نام کا کوئی کسٹمر نہیں ملا۔ (No customer called '{unknown}'.)",
                       {"person": unknown, "customer_found": False})
    # A negative balance is an advance the shop owes back (UC-04), not negative
    # udhaar, so it is reported separately (same rule as the dashboard).
    total = sum(max(0.0, float(c.get("balance_due", 0.0) or 0)) for c in cmd.customers)
    advance = sum(max(0.0, -float(c.get("balance_due", 0.0) or 0)) for c in cmd.customers)
    reply = f"تمام کسٹمرز کا مجموعی بقایہ Rs. {total:.0f} ہے۔"
    english = f"All customers together owe Rs. {total:.0f}"
    if advance > 0:
        reply += f" (ایڈوانس جمع: Rs. {advance:.0f})"
        english += f"; advances held: Rs. {advance:.0f}"
    owing = sorted(((c["name"], float(c.get("balance_due", 0) or 0)) for c in cmd.customers), key=lambda x: -x[1])
    top = [(n, b) for n, b in owing if b >= 0.5][:3]  # "who owes me money": the biggest khatas
    if top:
        reply += " سب سے زیادہ: " + "، ".join(f"{n} {_rs(b)}" for n, b in top) + "۔"
        english += ". Most: " + ", ".join(f"{n} {_rs(b)}" for n, b in top)
    return _result(intent, f"{reply} ({english}.)", {"total_pending": total, "total_advance": advance})


async def _add_customer(cmd: _Cmd) -> Dict[str, Any]:
    intent = "add_customer"
    from app.models.schemas import CustomerCreate
    from app.services.customer_service import create_customer
    said = _customer_details(cmd.text)
    name = said["name"]
    saved = {"name": name, "phone": said["phone"] or "", "address": said["address"] or "",
             "opening_balance": said["opening_balance"] or 0.0, "credit_limit": said["credit_limit"] or 0.0,
             "type": said["type"] or "regular"}
    entities = dict(saved)
    if len(name) < 2:
        return _result(intent, "نئے کسٹمر کا نام کیا ہے؟ (What is the customer's name?)", entities, follow_up_prompt="ASK_NAME")
    if any((c.get("name") or "").strip().lower() == name.lower() for c in cmd.customers):
        return _result(intent, f"⚠️ '{name}' نام کا کسٹمر پہلے سے موجود ہے۔ (A customer called '{name}' already exists.)", entities)
    opening, limit = saved["opening_balance"], saved["credit_limit"]
    for amount in (opening, limit):
        if amount > MAX_VOICE_AMOUNT:
            return _too_large(intent, amount, entities)
    skip = "نہ ہو تو 'نہیں' کہیں۔"
    questions = (  # one at a time, only for a detail neither said nor skipped (limit and category are never asked)
        ("ASK_PHONE", "phone", f"{name} کا فون نمبر کیا ہے؟ {skip} (What is {name}'s phone number? Say 'nahi' if there is none.)"),
        ("ASK_ADDRESS", "address", f"{name} کا پتہ کیا ہے؟ {skip} (What is {name}'s address? Say 'nahi' to skip it.)"),
        ("ASK_OPENING_BALANCE", "opening_balance",
         f"کیا {name} کا پہلے سے ادھار ہے؟ کتنا؟ {skip} (Does {name} already owe you money? How much? Say 'nahi' if not.)"),
    )
    toks = cmd.tokens
    heard_part = said["phone"] is None and any(  # "number 300ز": digits after 'number' that are not a whole number
        t in _PHONE_WORDS and i + 1 < len(toks) and re.search(r"\d", toks[i + 1])
        for i, t in enumerate(toks))
    if heard_part and "ASK_PHONE" in cmd.can_answer:
        return _result(intent, f"📞 {name} کا نمبر پورا سمجھ نہیں آیا۔ گیارہ ہندسے بولیں، جیسے 0300 1234567، یا 'نہیں' کہیں۔ "
                               f"(The number was not clear: say all 11 digits, like 0300 1234567, or 'nahi'.)",
                       entities, follow_up_prompt="ASK_PHONE")
    for kind, detail, question in questions:
        if said[detail] is None and kind in cmd.can_answer:
            return _result(intent, question, entities, follow_up_prompt=kind)
    label = saved["phone"] or "نمبر نہیں"
    confirm = (f"نیا کسٹمر '{name}' شامل کریں؟ فون: {label} · پتہ: {saved['address'] or 'نہیں'} · "
               f"پرانا ادھار: {_rs(opening) if opening else 'نہیں'} · "
               f"ادھار کی حد: {_rs(limit) if limit else 'کوئی حد نہیں'} · قسم: {_KIND_LABEL[saved['type']]}")
    like = [c["name"] for _, c in _person_scores({_canon(t) for t in _tokens(_prep(name))}, set(), cmd.customers)]
    if like:  # "naya customer Raza" when "Ali Raza" is already there: maybe the same person
        names = ", ".join(like[:3])
        confirm += f" ⚠️ ملتے جلتے نام پہلے سے موجود ہیں: {names}۔ (Similar customers already exist: {names}.)"
    other = _phone_owner(saved["phone"], cmd.customers)
    if other:
        confirm += f" ⚠️ یہ نمبر پہلے سے '{other}' کا ہے۔ (This number is already saved for {other}.)"
    plan = dict(saved)

    async def write():
        new = await create_customer(CustomerCreate(**saved))
        return (f"✅ نیا کسٹمر '{name}' (فون: {label}) کامیابی سے شامل ہو گیا۔", {"customer_id": new["id"], **saved})

    return await _finish(cmd, intent, entities, confirm, plan, write)


_DETAIL_LABEL = {"phone": "نمبر", "address": "پتہ", "credit_limit": "ادھار کی حد", "type": "قسم"}


def _detail_shown(field: str, value: Any) -> str:
    if field == "credit_limit":
        return _rs(value) if value else "کوئی حد نہیں"
    if field == "type":
        return _KIND_LABEL.get(value, str(value))
    return str(value or "") or "نہیں"


async def _update_customer(cmd: _Cmd) -> Dict[str, Any]:
    """A known customer's phone, address, credit limit or category, changed after a yes (the owner's request, 8 Dec
    2026). The old udhaar is never changed this way: a balance moves only through sales and payments."""
    intent = "update_customer"
    from app.models.schemas import CustomerUpdate
    from app.services.customer_service import update_customer
    said = _customer_details(cmd.text)
    c, options = _match_person({_canon(t) for t in _tokens(_prep(said["name"]))}, set(), cmd.customers)
    if options:
        return _ask_which(intent, options)
    if not c:
        return _result(intent, "❓ کس کسٹمر کی تفصیل بدلنی ہے؟ پورا نام بولیں۔ (Which customer? Please say the full name.)")
    name = c["name"]
    old = {"phone": _phone_digits(str(c.get("phone") or "")) or str(c.get("phone") or ""),
           "address": str(c.get("address") or ""), "credit_limit": float(c.get("credit_limit") or 0.0),
           "type": c.get("type") or "regular"}
    new = {"phone": said["phone"] or None, "address": said["address"] or None, "credit_limit": said["credit_limit"],
           "type": said["type"]}
    changes = {f: v for f, v in new.items() if v is not None
               and (v.strip().lower() != old[f].strip().lower() if f == "address" else v != old[f])}
    entities = {"customer_id": c["id"], "person": name, **changes}
    if not changes:
        shown = " · ".join(f"{_DETAIL_LABEL[f]}: {_detail_shown(f, v)}" for f, v in new.items() if v is not None)
        return _result(intent, f"ℹ️ {name} کی یہ تفصیل پہلے سے یہی ہے ({shown})، کچھ نہیں بدلا۔ "
                               f"({name} already has these details; nothing was changed.)", entities)
    if changes.get("credit_limit", 0.0) > MAX_VOICE_AMOUNT:
        return _too_large(intent, changes["credit_limit"], entities)
    confirm = f"{name} کی تفصیل بدلیں؟ " + " · ".join(
        f"{_DETAIL_LABEL[f]}: {_detail_shown(f, old[f])} → {_detail_shown(f, v)}" for f, v in changes.items())
    other = _phone_owner(changes.get("phone", ""), cmd.customers, skip_id=c["id"])
    if other:
        confirm += f" ⚠️ یہ نمبر پہلے سے '{other}' کا ہے۔ (This number is already saved for {other}.)"
    if said["opening_balance"] is not None:
        confirm += (" ⚠️ پرانا ادھار آواز سے نہیں بدلتا، وہ صرف بِکری اور وصولی سے بدلتا ہے۔ "
                    "(The old udhaar is not changed by voice; it moves only with sales and payments.)")
    plan = {"customer_id": c["id"], **changes}

    async def write():
        await update_customer(c["id"], CustomerUpdate(**changes))
        return f"✅ {name} کی تفصیل بدل دی گئی۔ ({name}'s details were updated.)", {**entities}

    return await _finish(cmd, intent, entities, confirm, plan, write)


async def _add_product(cmd: _Cmd) -> Dict[str, Any]:
    intent = "add_product"
    from app.models.schemas import ProductCreate
    from app.services.inventory_service import create_product
    name = _name_from_command(cmd.text)
    spoken = next((_UNIT_OF[t] for t in cmd.tokens if t in _UNIT_OF), "kg")
    unit = spoken if spoken in _PRODUCT_UNITS else {"ml": "litre", "paao": "kg", "bottle": "piece"}.get(spoken, "kg")
    price = cmd.amount
    entities = {"product": name, "price": price, "unit": unit}
    if not name:
        return _result(intent, "نئے پروڈکٹ کا نام کیا ہے؟ (What is the product's name?)", entities, follow_up_prompt="ASK_NAME")
    if price <= 0:
        return _result(intent, f"{name} کی قیمت کتنی ہے؟ (What is the price of {name} per {unit}?)", entities,
                       follow_up_prompt="ASK_AMOUNT")
    if price > MAX_VOICE_AMOUNT:
        return _too_large(intent, price, entities)
    if any(name.lower() in ((p.get("name") or "").strip().lower(), (p.get("urdu_name") or "").strip().lower())
           for p in cmd.products):
        return _result(intent, f"⚠️ '{name}' پہلے سے اسٹور میں موجود ہے۔ ('{name}' is already a product.)", entities)
    said = _expand_product_words({t for t in _tokens(_prep(name)) if t.isalpha()})
    same = next((p for p in cmd.products if _product_score(said, p) >= 100), None)
    if same:  # "naya product cheeni" when Sugar / چینی is already there
        return _result(intent, f"⚠️ '{name}' پہلے سے اسٹور میں '{same['name']}' کے نام سے موجود ہے۔ "
                               f"('{name}' is already a product: {same['name']}.)", entities)
    confirm = f"نیا پروڈکٹ '{name}' (قیمت: {_rs(price)}/{unit}) اسٹور میں شامل کریں؟"
    plan = {"name": name, "price": price, "unit": unit}

    async def write():
        await create_product(ProductCreate(name=name, urdu_name=name, category="General", unit=unit,
                                           buying_price=round(price * 0.85, 2), selling_price=price,
                                           current_stock=0.0,  # stock is added when the delivery arrives
                                           low_stock_threshold=5.0))
        return f"✅ نیا پروڈکٹ '{name}' (قیمت: {_rs(price)}/{unit}) شامل کر دیا گیا۔", None

    return await _finish(cmd, intent, entities, confirm, plan, write)


async def _restock_list(cmd: _Cmd) -> Dict[str, Any]:
    intent = "restock_list"
    try:
        data = await generate_demand_forecast()
    except Exception as ex:  # read-only
        return _result(intent, f"⚠️ فورکاسٹ دستیاب نہیں: {ex}")
    items = [i for i in (data.get("forecast_items") or data.get("forecasts") or []) if i.get("needs_restock")]
    if not items:
        return _result(intent, "تمام پروڈکٹس کا اسٹاک کافی ہے!")
    names = "، ".join(f"{i['product_name']} ({i.get('suggested_reorder_qty', 10):.0f} {i.get('unit', 'qty')})" for i in items)
    return _result(intent, f"دوبارہ منگوائیں: {names}۔")


def _named_products(cmd: _Cmd) -> List[Dict[str, Any]]:
    li = _line_items(cmd.tokens, cmd.products)
    seen, out = set(), []
    for p in [line[0] for line in li.lines] + [p for group in li.ambiguous for p in group]:
        if _pid(p) not in seen:
            seen.add(_pid(p))
            out.append(p)
    if not out:  # a unit mix-up does not matter for a look-up
        out = _match_products(cmd.tokens, cmd.products)
    return out


async def _check_price(cmd: _Cmd) -> Dict[str, Any]:
    intent = "check_price"
    found = _named_products(cmd)
    if found:
        lines = [f"{p['name']} کا ریٹ Rs. {_price(p):.0f} فی {p.get('unit', 'kg')} ہے۔" for p in found]
        return _result(intent, "\n".join(lines), {"products": [p["name"] for p in found], "prices": [_price(p) for p in found]})
    unknown = cmd.unknown_name()
    if unknown:
        return _result(intent, f"⚠️ '{unknown}' نام کا کوئی پروڈکٹ نہیں ملا۔ (No product called '{unknown}'.)")
    return _result(intent, "❓ براہ کرم پروڈکٹ کا نام بتائیں جس کا ریٹ معلوم کرنا ہے۔ (مثال: 'chawal ka rate kya hai')")


async def _check_stock(cmd: _Cmd) -> Dict[str, Any]:
    intent = "check_stock"
    found = _named_products(cmd)
    if found:
        lines = []
        for p in found:
            stk, thr = float(p.get("current_stock", 0) or 0), float(p.get("low_stock_threshold", 5) or 0)
            status = "⚠️ کم اسٹاک" if stk <= thr else "✅ کافی اسٹاک"
            lines.append(f"{p['name']}: {stk:.1f} {p.get('unit', 'unit')} ({status})")
        return _result(intent, "\n".join(lines), {"products": [p["name"] for p in found]})
    unknown = cmd.unknown_name()
    if unknown:
        return _result(intent, f"⚠️ '{unknown}' نام کا کوئی پروڈکٹ نہیں ملا۔ (No product called '{unknown}'.)")
    low = [p for p in cmd.products if p.get("current_stock", 0) <= p.get("low_stock_threshold", 5)]
    return _result(intent, f"کل {len(cmd.products)} پروڈکٹس۔ {len(low)} پروڈکٹس کا اسٹاک کم ہے۔",
                   {"total_products": len(cmd.products), "low_stock_count": len(low)})


async def _add_stock(cmd: _Cmd) -> Dict[str, Any]:
    intent = "add_stock"
    if _lowers_stock(cmd.tokens):
        return _result(intent, "⚠️ اسٹاک کم کرنا یا خراب مال نکالنا آواز سے درج نہیں ہوتا۔ Inventory سکرین سے Adjust Stock کریں۔ "
                               "(Lowering stock or writing off spoiled goods is done on the Inventory screen, not by voice.)")
    if not _says_add_stock(cmd.tokens):
        return _result(intent, "⚠️ اسٹاک صرف اضافے کے لیے آواز سے بدلتا ہے، جیسے '50 kilo cheeni stock mein add karo'۔ اسٹاک کی "
                               "گنتی درست کرنی ہو تو Inventory سکرین استعمال کریں۔ (By voice, stock is only added: say '50 kilo "
                               "cheeni stock mein add karo'. To correct a stock count, use the Inventory screen.)")
    goods = {_canon(w) for w in cmd.words if _match_products([w], cmd.products)}  # "Pak Sugar Mills" is not "sugar"
    supplier, near = _match_person(cmd.name_words - goods, cmd.phones, cmd.suppliers)
    supplier = supplier or (near[0] if near else None)
    if supplier or _price_said(cmd.tokens):  # a delivery records the stock and what is owed together
        who = f"'{supplier['name']}' " if supplier else ""
        return _result(intent, f"📦 سپلائر سے آیا مال (یا اس کی قیمت) Suppliers سکرین پر {who}کے Delivery بٹن سے درج کریں، "
                               f"اس سے اسٹاک اور سپلائر کا بقایا دونوں ایک ساتھ درج ہوتے ہیں۔ صرف اسٹاک بڑھانا ہو تو بولیں "
                               f"'50 kilo cheeni stock mein add karo'۔ (Goods from a supplier, or with their cost, are "
                               f"recorded with the Delivery button on the Suppliers screen{' for ' + supplier['name'] if supplier else ''}: "
                               f"that adds the stock and what you owe together, so the stock is not added twice. To add "
                               f"only the stock, say '50 kilo cheeni stock mein add karo'.)")
    li = _line_items(cmd.tokens, cmd.products)
    if li.ambiguous:
        return _ask_which(intent, li.ambiguous[0], prompt=None)
    if li.problems:
        return _result(intent, li.problems[0])
    if not li.lines:
        return _result(intent, "❓ براہ کرم پروڈکٹ کا نام اور مقدار بتائیں تاکہ اسٹاک میں اضافہ ہو سکے۔")
    if li.guessed:
        names = ", ".join(p["name"] for p, _, _ in li.lines if _pid(p) in li.guessed)
        return _result(intent, f"❓ {names} کی کتنی مقدار اسٹاک میں ڈالنی ہے؟ مقدار کے ساتھ بولیں، جیسے '50 kilo'۔ "
                               f"(How much {names} should be added? Say it with the quantity, e.g. '50 kilo'.)")
    if li.worth_used:
        return _result(intent, "⚠️ اسٹاک کے لیے مقدار بولیں (مثلاً '50 kilo'), رقم نہیں۔ (Say the quantity added, not an amount.)")
    if any(q <= 0 for _, q, _ in li.lines):
        return _result(intent, "⚠️ مقدار صفر سے زیادہ ہونی چاہیے۔ (The quantity must be more than zero.)")
    items = [f"{p['name']}: +{_fmt_qty(q)} {p.get('unit', '')}" for p, q, _ in li.lines]
    confirm = "اسٹاک میں اضافہ کریں؟ " + ", ".join(items)
    plan = {"lines": [[_pid(p), q] for p, q, _ in li.lines]}

    async def write():
        report = []
        for p, q, _ in li.lines:
            updated = await adjust_stock(_pid(p), q, reason=f"Voice AI stock addition: {cmd.text}")
            new_stock = float(updated.get("current_stock", float(p.get("current_stock", 0) or 0) + q))
            report.append(f"{p['name']}: +{_fmt_qty(q)} {p.get('unit', '')} (نیا اسٹاک: {new_stock:g})")
        return "✅ اسٹاک میں اضافہ:\n" + "\n".join(report), {"items": report}

    return await _finish(cmd, intent, {"items": items}, confirm, plan, write)


def _attendance_status(tokens: List[str]) -> Tuple[str, Optional[str]]:
    s = " " + " ".join(tokens) + " "
    neg = r"(?:\s\S+)?\s(?:nahi|nahin|nhi|نہیں)\s"
    if re.search(r"\s(?:aadhi|aadha|aadhe|adha|adhi|half)\s(?:din|day|chutti|chhutti)\s|\shalfday\s|آدھا دن|آدھی چھٹی|آدھے دن", s):
        return "half_day", None
    leave = r"(?:chutti|chhutti|chuti|chhuti|leave|چھٹی)"
    if re.search(rf"\s{leave}\s", s) and not re.search(rf"\s{leave}{neg}", s):
        sick = re.search(r"bimar|beemar|sick|بیمار|علیل|tabiyat|طبیعت", s)
        return "leave", "sick" if sick else "casual"
    absent = r"(?:absent|ghair hazir|gair hazir|ghairhazir|غیر حاضر|غیرحاضر)"
    if re.search(rf"\s{absent}{neg}", s):
        return "present", None
    if re.search(rf"\s{absent}\s|\s(?:nahi|nahin|nhi)\s(?:aaya|aya|aayi|ayi|aaye|aye|aai|aa)\s|\sنہیں\s(?:آیا|آئی|آئے|آ)\s", s):
        return "absent", None
    if " off " in s:
        return "off", None
    return "present", None


async def _mark_attendance(cmd: _Cmd) -> Dict[str, Any]:
    intent = "mark_attendance"
    from app.services.employee_service import _today_local
    emp, options = _match_person(cmd.name_words, set(), cmd.employees)
    if not emp and not options:
        if cmd.role == "employee" and cmd.user.get("employee_id"):
            emp = next((e for e in cmd.employees if e.get("id") == cmd.user["employee_id"]), None)
        elif len(cmd.employees) == 1 and not cmd.words & {"mujhe", "meri", "mera", "مجھے", "میری"}:
            emp = cmd.employees[0]
    if options:
        return _ask_which(intent, options)
    if not emp:
        gone, _ = _match_person(cmd.name_words, set(), cmd.inactive_employees)
        if gone:
            return _result(intent, f"⚠️ {gone['name']} اب ملازم نہیں (inactive)۔ ({gone['name']} is no longer active.)")
        return _result(intent, "❓ ملازم کا نام بتائیں جس کی حاضری لگانی ہے۔")
    other = _another_person(cmd.name_words, emp, cmd.employees + cmd.inactive_employees)
    if other:  # "Bilal aur Ali Helper dono aaye"
        return _one_at_a_time(intent, emp, other)
    if cmd.says(_OTHER_DAY):  # "Bilal ki kal ki hazri": voice marks today only
        return _result(intent, f"⚠️ آواز سے صرف آج کی حاضری لگتی ہے۔ کسی اور دن کی حاضری Attendance سکرین سے لگائیں۔ "
                               f"(Voice marks only today's attendance. Use the Attendance screen for {emp['name']} on "
                               f"another day.)", {"person": emp["name"]})
    status, leave_type = _attendance_status(cmd.tokens)
    date = _today_local()  # Pakistan date, the same day the attendance rules use
    entities: Dict[str, Any] = {"person": emp["name"], "status": status, "employee_id": emp.get("id"), "date": date}
    if leave_type:
        entities["leave_type"] = leave_type
    if cmd.role == "employee" and (emp.get("id") != cmd.user.get("employee_id") or status != "present"):
        return _refused(intent, cmd.text)
    label = status.upper() + (f" ({leave_type})" if leave_type else "")
    confirm = f"{emp['name']} کی آج کی حاضری '{label}' درج کریں؟"
    plan = {"employee_id": emp.get("id"), "status": status, "date": date, "leave_type": leave_type}

    async def write():
        await mark_attendance(AttendanceMark(employee_id=emp["id"], date=date, status=status, leave_type=leave_type),
                              actor=cmd.user)
        return f"✅ {emp['name']} کی حاضری آج '{label}' درج کی گئی۔", None

    return await _finish(cmd, intent, entities, confirm, plan, write)


# Months as spoken ("June ki tankhwah", "پچھلے مہینے کی"). Short forms that are also names or words
# ("Jan", "May") are left out.
_MONTH_NAMES = {
    1: "january جنوری", 2: "february feb فروری", 3: "march مارچ", 4: "april اپریل", 5: "مئی", 6: "june جون",
    7: "july جولائی", 8: "august aug اگست", 9: "september sept ستمبر", 10: "october oct اکتوبر",
    11: "november nov نومبر", 12: "december dec دسمبر",
}
_MONTH_OF = {w: m for m, words in _MONTH_NAMES.items() for w in words.split()}
_URDU_MONTHS = [words.split()[-1] for _, words in sorted(_MONTH_NAMES.items())]
_MONTH_WORDS = set("mahine mahina maheene maheena month مہینے مہینہ ماہ".split())
_LAST_WORDS = set("pichle pichhle pichla pichhla guzishta last پچھلے پچھلا گزشتہ".split())
_THIS_WORDS = set("is iss this اس".split())


def _spoken_month(tokens: List[str]) -> Optional[str]:
    """'2026-06' for 'June' (this year, or last year for a month still to come), 'is mahine' or
    'pichle mahine'; None when no month is said."""
    now = datetime.now(timezone(timedelta(hours=5)))
    for i, t in enumerate(tokens):
        if t in _MONTH_OF:
            m = _MONTH_OF[t]
            return f"{now.year if m <= now.month else now.year - 1}-{m:02d}"
        if t in _MONTH_WORDS and i:
            if tokens[i - 1] in _THIS_WORDS:
                return f"{now.year}-{now.month:02d}"
            if tokens[i - 1] in _LAST_WORDS:
                year, month = (now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12)
                return f"{year}-{month:02d}"
    return None


_WHEN_WORDS = (set("kal کل yesterday parson parso parsun parsoon پرسوں".split()) | _AGO_WORDS | _TARIKH | _WEEK_WORDS
               | _YEAR_WORDS | _MONTH_WORDS | set(_MONTH_OF))
_NOT_WHEN = _WORTH | _WALA | {"tak", "تک"}  # "kal ka / kal wala / kal tak": what the money is for, not when
_SAVED_TODAY = {"create_order", "supplier_payment", "add_stock"}  # these have no date of their own
_TODAY_NOTE = " ⚠️ یہ آج کی تاریخ میں درج ہوگا۔ (This is saved with today's date.)"
_SAY_THE_DAY = (" ⚠️ یہ آج کی تاریخ میں درج ہوگا؛ کسی اور دن کے لیے دن بتائیں، جیسے 'kal' یا '5 tarikh'۔ "
                "(This is saved with today's date; for another day say the day, e.g. 'kal' or '5 tarikh'.)")


def _pk_today():
    return datetime.now(timezone(timedelta(hours=5))).date()


def _entry_day(cmd: "_Cmd") -> Tuple[Optional[str], bool]:
    """The day an entry was made, when the command names one: ('2026-12-05', True) for 'kal / parson /
    3 din pehle / 5 tarikh ko 500 diye'; (None, True) for a span ('pichle hafte'); (None, False) when no day
    is named, or the day only says what the money is for ('kal ka udhaar', 'June ka kiraya')."""
    toks = list(cmd.tokens)
    for i, t in enumerate(cmd.tokens):
        if t not in _WHEN_WORDS:
            continue
        nxt = cmd.tokens[i + 1] if i + 1 < len(cmd.tokens) else ""
        later = set(cmd.tokens[i:_clause_from(cmd.tokens, i) + 1]) & (_FUTURE | _PAY_LATER_VERBS)
        if nxt in _NOT_WHEN or later:  # "kal ka udhaar", "kal wala", "kal tak"; "baqi kal dega", "paise kal dega"
            toks[i] = "_"
    period = _report_period(toks)
    if not period or period[0] == "today":
        return None, False
    key, start, end = period[0], period[1], period[2]
    if key in ("yesterday", "day_before_yesterday", "days_ago", "date") and start == end:
        return (start, True) if start != _pk_today().isoformat() else (None, False)
    return None, True


def _stamp_on(day: str) -> str:
    """A UTC timestamp on the given Pakistan date, at the time of day it is now (so that day's entries keep order)."""
    back = (_pk_today() - datetime.strptime(day, "%Y-%m-%d").date()).days
    return (datetime.now(timezone.utc) - timedelta(days=back)).isoformat()


def _dated(day: Optional[str]) -> str:
    return f" (تاریخ / date: {day})" if day else ""


def _month_label(month: str) -> Tuple[str, str]:
    """('جون 2026', 'June 2026') for '2026-06'."""
    year, m = int(month[:4]), int(month[5:7])
    return f"{_URDU_MONTHS[m - 1]} {year}", f"{datetime(year, m, 1):%B} {year}"


async def _pay_salary(cmd: _Cmd) -> Dict[str, Any]:
    """SRS Table 4.16 pay_salary (employee, month, wallet): pays the employee's salary from the month's
    finalized payroll, at the payroll amount, as the Payroll screen does (UC-07 step 4, SDD markPaid).
    Nothing is paid before the month is finalized and no other amount is taken, so Payroll can never
    pay the same salary a second time."""
    intent = "pay_salary"
    emp, options = _match_person(cmd.name_words, set(), cmd.employees)
    said = cmd.amount
    month = _spoken_month(cmd.tokens)
    entities: Dict[str, Any] = {"person": emp["name"] if emp else "", "amount": said,
                                "payment_method": cmd.wallet, "month": month}
    if options:
        return _ask_which(intent, options, entities)
    if not emp:
        gone, _ = _match_person(cmd.name_words, set(), cmd.inactive_employees)
        if gone:
            return _result(intent, f"⚠️ {gone['name']} اب ملازم نہیں (inactive)، تنخواہ درج نہیں ہو گی۔ "
                                   f"({gone['name']} is no longer active.)", entities)
        return _result(intent, "⚠️ کس ملازم کو تنخواہ دینی ہے؟ (Which employee?)", entities)
    other = _another_person(cmd.name_words, emp, cmd.employees + cmd.inactive_employees)
    if other:
        return _one_at_a_time(intent, emp, other)
    name = emp["name"]
    if cmd.says(_ADVANCE_WORDS):  # an advance is not a finalized month's salary (UC-07)
        return _result(intent, f"⚠️ پیشگی (ایڈوانس) تنخواہ آواز سے نہیں دی جاتی۔ تنخواہ پے رول سے دی جاتی ہے: مہینہ ختم ہونے پر "
                               f"Payroll سکرین پر حساب لگا کر فائنل کریں، پھر {name} کی تنخواہ دیں۔ (An advance on salary is not "
                               f"given by voice. Salary is paid from Payroll: finalize the month on the Payroll screen, then "
                               f"pay {name}.)", entities)
    from app.services.payroll_service import get_payroll_runs, pay_payroll_line
    runs = sorted(await get_payroll_runs(), key=lambda r: r["month"])

    def line_of(run: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        return next((l for l in run.get("lines") or [] if l.get("employee_id") == emp["id"]), None)

    if month is None:  # the latest finalized month whose salary is still to be paid
        waiting = [r for r in runs if r["status"] == "finalized" and line_of(r) and not line_of(r).get("paid")]
        if not waiting:
            paid = [r["month"] for r in runs if line_of(r) and line_of(r).get("paid")]
            done_ur = f" ({_month_label(paid[-1])[0]} کی ادا ہو چکی)" if paid else ""
            done_en = f" ({_month_label(paid[-1])[1]} is already paid)" if paid else ""
            return _result(intent, f"⚠️ {name} کی کوئی فائنل شدہ تنخواہ باقی نہیں{done_ur}۔ تنخواہ پے رول سے دی جاتی ہے: "
                                   f"مہینہ ختم ہونے پر Payroll سکرین پر حساب لگا کر فائنل کریں، پھر تنخواہ دیں۔ "
                                   f"(No finalized salary is waiting for {name}{done_en}. Salary is paid from payroll: "
                                   f"calculate and finalize the month on the Payroll screen, then pay it.)", entities)
        run = waiting[-1]
    else:
        run = next((r for r in runs if r["month"] == month), None)
        if not run or run["status"] == "calculated":
            ur, en = _month_label(month)
            return _result(intent, f"⚠️ {ur} کا پے رول ابھی فائنل نہیں ہوا۔ پہلے Payroll سکرین پر حساب لگا کر فائنل کریں، "
                                   f"پھر تنخواہ دیں۔ (Payroll for {en} is not finalized yet. Calculate and finalize it "
                                   f"on the Payroll screen, then pay the salary.)", entities)
    month = entities["month"] = run["month"]
    ur, en = _month_label(month)
    line = line_of(run)
    if not line:
        return _result(intent, f"⚠️ {name} {ur} کے پے رول میں شامل نہیں۔ ({name} is not in the payroll for {en}.)", entities)
    if line.get("paid"):
        how = str(line.get("paid_wallet") or "").upper()
        return _result(intent, f"⚠️ {name} کی {ur} کی تنخواہ پہلے ہی ادا ہو چکی ہے ({how})۔ "
                               f"({name}'s salary for {en} is already paid.)", entities)
    net = float(line.get("calculated_salary") or 0)
    entities["amount"] = net
    if said > 0 and abs(said - net) >= 1:
        return _result(intent, f"⚠️ پے رول کے مطابق {name} کی {ur} کی تنخواہ {_rs(net)} ہے، {_rs(said)} نہیں۔ "
                               f"آدھی یا پیشگی تنخواہ آواز سے درج نہیں ہوتی؛ پوری تنخواہ کے لیے بولیں '{name} ki tankhwah de do'۔ "
                               f"(Payroll says {name}'s salary for {en} is {_rs(net)}, not {_rs(said)}. Part or advance "
                               f"salary is not recorded by voice; say '{name} ki tankhwah de do' to pay {_rs(net)}.)",
                       dict(entities, said_amount=said))
    if net <= 0:
        return _result(intent, f"⚠️ {name} کی {ur} کی تنخواہ Rs. 0 بنتی ہے، ادا کرنے کو کچھ نہیں۔ "
                               f"({name}'s salary for {en} comes to Rs. 0.)", entities)
    _, warning = await _wallet_warning(cmd.wallet, net)
    confirm = (f"{name} کی {ur} کی تنخواہ {_rs(net)} ({cmd.wallet.upper()}) ادا کریں؟ "
               f"(Pay {name}'s salary for {en}, {_rs(net)} as in Payroll?){warning}")
    plan = {"employee_id": emp["id"], "payroll_id": run["id"], "month": month, "amount": net, "wallet": cmd.wallet}

    async def write():
        await pay_payroll_line(run["id"], emp["id"], wallet=cmd.wallet)
        return (f"✅ {name} کو {ur} کی تنخواہ {_rs(net)} {cmd.wallet.upper()} سے ادا کی گئی اور Payroll میں درج ہو گئی۔ "
                f"({name}'s salary for {en} is paid and marked in Payroll.)"), None

    return await _finish(cmd, intent, entities, confirm, plan, write)


def _discount_from(tokens: List[str], subtotal: float) -> float:
    for value, _, e in _number_runs(tokens):
        _, nxt, nxt2 = _next_after(tokens, e)
        if nxt in _PERCENT:
            return round(subtotal * value / 100, 2)
        if _discount_follows(nxt, nxt2):
            return float(value)
    return 0.0


_PER_WORDS = {"fi", "per", "فی", "har"}
_RATE_WORDS = {"hisaab", "hisab", "حساب", "rate", "ریٹ"}


def _unit_rate(tokens: List[str]) -> Optional[Tuple[float, Optional[str], int, int]]:
    """'140 rupay kilo', '140 ka kilo', '140 fi kilo', '140 ke hisaab se': a price per unit, as
    (price, unit or None for the product's own unit, first token, last token)."""
    n = len(tokens)
    for value, s, e in _number_runs(tokens):
        j = e + 1
        money = j < n and tokens[j] in _MONEY
        if money:
            j += 1
        if j >= n:
            continue
        if tokens[j] in _WORTH or tokens[j] in _PER_WORDS:
            if j + 1 < n and tokens[j + 1] in _UNIT_OF:
                return value, _UNIT_OF[tokens[j + 1]], s, j + 1
            if tokens[j] in _WORTH and j + 1 < n and tokens[j + 1] in _RATE_WORDS:
                return value, None, s, j + 1
        elif money and tokens[j] in _UNIT_OF:
            return value, _UNIT_OF[tokens[j]], s, j
    return None


def _stated_price(tokens: List[str], skip: Set[int] = frozenset()) -> float:
    """'2 kilo cheeni 250 rupay mein' / 'cheeni ki bori 6500 ki': the price the customer is charged (0 when none is said).

    Only called when the quantity came from a unit, so 'N ki' here is the price, not a Rs.-worth line.
    Numbers in `skip` (a rate per unit, money paid now) are not the price."""
    for value, money, s, e in _amount_candidates(tokens):
        if s in skip:
            continue
        _, nxt, _ = _next_after(tokens, e)
        if money or nxt in _IN_WORDS or nxt in _WORTH:
            return value
    return 0.0


def _paid_now(tokens: List[str], skip: Set[int] = frozenset()) -> Tuple[float, Optional[int]]:
    """'500 diye' / '500 cash diye' / 'naqad 500': money paid now in a sale, and where it was said."""
    for value, _, s, e in _amount_candidates(tokens):
        if s in skip:
            continue
        _, nxt, nxt2 = _next_after(tokens, e)
        prev = tokens[s - 1] if s else ""
        if (nxt in _PAID_CUES or (nxt in _TOOK_WORDS and nxt != "li")
                or (nxt in _WALLET_WORDS and (not nxt2 or nxt2 in _PAID_CUES or nxt2 in _FROM_WORDS))
                or (nxt in ("de", "دے") and (nxt2 in _GAVE_WORDS or nxt2 in _GONE_WORDS)) or prev in _CASH_WORDS):
            return value, s
    return 0.0, None


def _left_on_khata(tokens: List[str]) -> float:
    """'250 baqi likh do': the part of a sale left on the khata (0 when none is said)."""
    for value, s, e in _number_runs(tokens):
        _, nxt, _ = _next_after(tokens, e)
        prev = tokens[s - 1] if s else ""
        if nxt in _BALANCE_WORDS or (prev in _BALANCE_WORDS and nxt not in _PAID_CUES):
            return value
    return 0.0


def _clause_from(tokens: List[str], i: int) -> int:
    """Index of the last token of the clause that starts at i (up to 'aur', a comma or the end)."""
    j = i
    while j + 1 < len(tokens) and tokens[j + 1] not in _SPLIT_WORDS:
        j += 1
    return j


def _pay_later_span(tokens: List[str]) -> Optional[Tuple[int, int]]:
    """'paise baad mein', 'paise kal dega', 'paise nahi diye', 'baad mein de dega': the part of a sale
    command saying it is not paid yet, as (first token, last token)."""
    for i, t in enumerate(tokens):
        if t not in _MONEY_NOUNS and t not in _LATER_WORDS:
            continue
        j = _clause_from(tokens, i)
        clause = set(tokens[i:j + 1])
        if t in _MONEY_NOUNS and clause & (_LATER_WORDS | _FUTURE | _NEGATION):
            return i, j
        if t in _LATER_WORDS and clause & _PAY_LATER_VERBS:
            return i, j
    return None


def _rest_later_span(tokens: List[str]) -> Optional[Tuple[int, int]]:
    """'Ali ne 500 diye, baqi kal dega': the part about the rest, which is for later; the payment is now."""
    for i, t in enumerate(tokens):
        if t in _BALANCE_WORDS:
            j = _clause_from(tokens, i)
            if set(tokens[i:j + 1]) & (_FUTURE | _LATER_WORDS):
                return i, j
    return None


def _took_away(tokens: List[str]) -> bool:
    """'2 kilo cheeni le gaya' / 'Ali ne 2 kilo cheeni li': a customer took goods (a sale, not stock coming in)."""
    pairs = list(zip(tokens, tokens[1:]))
    if any(a in ("le", "لے") and b in _GONE_WORDS for a, b in pairs):
        return True
    return bool(set(tokens) & {"ne", "نے"}) and bool(set(tokens) & _TOOK_WORDS)


def _is_arrival(tokens: List[str]) -> bool:
    return bool(set(tokens) & _ARRIVAL) or any(
        a in ("aa", "آ") and b in ("gayi", "gaya", "gaye", "گئی", "گیا", "گئے") for a, b in zip(tokens, tokens[1:]))


def _says_add_stock(tokens: List[str]) -> bool:
    """'add karo', 'stock mein daalo', 'aaya', 'khareeda': stock is being added (not set, lowered or asked about)."""
    if set(tokens) & _ADD_STOCK_WORDS or _is_arrival(tokens):
        return True
    for i, t in enumerate(tokens[:-1]):
        if t in ("stock", "اسٹاک", "سٹاک") and tokens[i + 1] in (_IN_WORDS | {"me", "in"}):
            if not (i + 2 < len(tokens) and tokens[i + 2] in _FROM_WORDS):  # "stock mein se nikalo"
                return True
    return False


def _lowers_stock(tokens: List[str]) -> bool:
    """'5 kilo kam karo', 'kharab ho gaya', 'nikalo': stock taken out, which voice does not record."""
    if set(tokens) & _DECREASE_WORDS:
        return True
    return any(a in ("kam", "کم") and b in _DO_VERBS for a, b in zip(tokens, tokens[1:]))


def _says_give(tokens: List[str]) -> bool:
    """'do' / 'de do' / 'becho' said as a verb; in 'do kilo' / 'do sau' it is the number two."""
    for i, t in enumerate(tokens):
        if t in _GIVE_WORDS or t in _SELL_WORDS:
            nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
            if t in ("do", "دو") and (nxt in _UNIT_OF or nxt in _MULTIPLIERS or _numberish(nxt)):
                continue
            return True
    return False


def _says_short(tokens: List[str]) -> bool:
    """'cheeni 2 kilo kam hai', 'cheeni khatam ho gayi': stock running short. Not '20 kam' (Rs. 20 off) or a
    trailing 'kam' ('2 kilo cheeni do thoda kam'), which asks for a lower price."""
    for i, t in enumerate(tokens):
        if t not in _LOW_WORDS:
            continue
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        prev = tokens[i - 1] if i else ""
        if not (nxt in _SHORT_AFTER or (not nxt and t not in ("kam", "کم"))):
            continue
        if _numberish(prev) or prev in _MONEY or prev in _WORTH:
            continue
        return True
    return False


def _price_said(tokens: List[str]) -> bool:
    """'6000 ki', '6000 rupay': money said for goods (a cost), not only their quantity."""
    if any(money for _, money, _, _ in _amount_candidates(tokens)):
        return True
    return any(_next_after(tokens, e)[1] in _WORTH and not (e + 1 < len(tokens) and tokens[e + 1] in _UNIT_OF)
               for _, _, e in _number_runs(tokens))


def _taken_off(tokens: List[str]) -> float:
    """'Ali ka 200 maaf kar do', '50 chhod diye': an amount let go (Rs. 200)."""
    for value, _, e in _number_runs(tokens):
        _, nxt, nxt2 = _next_after(tokens, e)
        if _discount_follows(nxt, nxt2):
            return value
    return 0.0


def _paid_before_name(tokens: List[str], record: Dict[str, Any]) -> bool:
    """'paid Hamza Traders 5000': the shop paid them. In 'Hamza Traders paid 5000' they paid the shop."""
    name = set(_name_tokens(record.get("name") or ""))
    said = [i for i, t in enumerate(tokens) if _canon(t) in name]
    paid = [i for i, t in enumerate(tokens) if t in ("paid", "pay")]
    return bool(said and paid and paid[0] < said[0])


def _shop_paid(tokens: List[str], record: Dict[str, Any]) -> bool:
    """'paid Ali 500', 'paid 500 to Ali', 'gave 500 to Ali Raza': the shop paid them. '500 paid by Ali' is money in."""
    name = set(_name_tokens(record.get("name") or ""))
    said = [i for i, t in enumerate(tokens) if _canon(t) in name]
    if not said:
        return False
    before = tokens[said[0] - 1] if said[0] else ""
    return before not in ("by", "from") and (before == "to" or _paid_before_name(tokens, record))


def _named_before_paid(tokens: List[str], record: Dict[str, Any]) -> bool:
    """'Noor paid 200 today': they paid the shop (the name comes before 'paid'). In 'paid Noor 200' the shop paid them."""
    name = set(_name_tokens(record.get("name") or ""))
    said = [i for i, t in enumerate(tokens) if _canon(t) in name]
    paid = [i for i, t in enumerate(tokens) if t in ("paid", "pays")]
    return bool(said and paid and said[0] < paid[0])


def _asks_what_shop_owes(cmd: _Cmd) -> bool:
    """'suppliers ka balance', 'mujhe kitna dena hai', 'how much do I owe': what the shop owes, not what it is owed."""
    return bool(cmd.words & _SUPPLIER_WORDS) or bool(cmd.words & _WE_OWE and cmd.words & _OWE_WORDS)


def _pays_whole_khata(cmd: _Cmd) -> bool:
    """'Ali ne poora hisaab chuka diya': the whole balance paid, with no amount said."""
    return (cmd.amount <= 0 and _from_person(cmd.tokens) and cmd.says(_FULL_WORDS)
            and cmd.says(_KHATA_WORDS | _CREDIT_WORDS) and cmd.says(_REPAY_WORDS | _GAVE_WORDS | _PAY_WORDS))


def _gives_money(cmd: _Cmd) -> bool:
    """'Ali ko 750 cash se do': an amount given to a person, with no product or goods said."""
    if not cmd.words & _TO_WORDS or cmd.amount <= 0 or cmd.words & _GOODS_WORDS:
        return False
    if not (cmd.customer or cmd.named_buyer()):
        return False
    money_said = any(money for _, money, _, _ in _amount_candidates(cmd.tokens)) or bool(cmd.words & _WALLET_WORDS)
    return money_said or cmd.amount >= 50


def _says_on_khata(cmd: _Cmd) -> bool:
    """'udhaar' / 'khate mein'; 'Ali ke naam likh do'; 'paise baad mein / kal dega / nahi diye': not paid now."""
    if cmd.says(_CREDIT_WORDS) or _pay_later_span(cmd.tokens) is not None:
        return True
    if cmd.wallet_said() or cmd.says(_BILL_WORDS | {"parchi", "receipt", "پرچی", "رسید"}):  # "bill likh do": a bill
        return False
    return cmd.says(_WRITE_WORDS) or cmd.pair(_WORTH, _NAME_WORD)


def _one_amount_only(intent: str, cmd: _Cmd, entities: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """'Ali ne 500 aur Raza ne 300 diye', '300 cash aur 200 jazzcash': two payments, never merged into one."""
    values = [v for v, _, _, _ in _amount_candidates(cmd.tokens)]
    if len(values) < 2:
        return None
    ur, en = " اور ".join(_rs(v) for v in values), " and ".join(_rs(v) for v in values)
    return _result(intent, f"⚠️ ایک کمانڈ میں ایک ہی رقم بولیں: {ur} سنائی دیے۔ ہر ادائیگی الگ بولیں یا کل رقم بولیں۔ "
                           f"(I heard more than one amount: {en}. Say each payment separately, or say the total.)",
                   dict(entities, amounts=values))


def _one_person_only(intent: str, c: Dict[str, Any]) -> Dict[str, Any]:
    return _result(intent, f"⚠️ ایک وقت میں ایک کسٹمر کا بولیں: '{c['name']}' ایک ہی کسٹمر ہے۔ "
                           f"(Say one customer at a time; '{c['name']}' is a single customer.)")


async def _create_order(cmd: _Cmd) -> Dict[str, Any]:
    intent = "create_order"
    is_credit = _says_on_khata(cmd)
    if cmd.says(_RETURN_WORDS):
        return _result(intent, "↩️ واپسی آواز سے درج نہیں ہوتی۔ آرڈر کی سکرین سے Return کریں۔ "
                               "(Returns are recorded from the order screen.)")
    if _is_arrival(cmd.tokens) and not _took_away(cmd.tokens):
        return _result(intent, "📦 یہ مال آنے کی بات لگتی ہے، فروخت نہیں۔ اسٹاک کے لیے بولیں: '50 kilo cheeni stock add karo'۔ "
                               "(This sounds like stock arriving, not a sale. Say '50 kilo cheeni stock add karo'.)")
    if cmd.says(_DECREASE_WORDS) and not _says_give(cmd.tokens):  # "5 kilo cheeni kharab ho gayi": not a sale
        # ("2 ande do, purane toot gaye the" gives two new ones: a sale)
        return _result(intent, "⚠️ خراب یا ضائع مال فروخت نہیں۔ اسٹاک سے نکالنا ہو تو Inventory سکرین سے Adjust Stock کریں۔ "
                               "(Spoiled or lost goods are not a sale. To take them out of stock, use Adjust Stock on the "
                               "Inventory screen.)")
    li = _line_items(cmd.tokens, cmd.products)
    if li.ambiguous:
        return _ask_which(intent, li.ambiguous[0], prompt=None)
    if li.problems:
        return _result(intent, li.problems[0])
    if not li.lines:
        if _gives_money(cmd):
            who = cmd.customer["name"] if cmd.customer else (cmd.named_buyer() or "")
            return _paid_out(intent, cmd, who, cmd.amount,
                             {"person": who, "amount": cmd.amount, "payment_method": cmd.wallet})
        unknown = cmd.unknown_name()
        missing = f"'{unknown}' نہیں ملا۔ " if unknown else ""
        return _result(intent, f"❓ {missing}براہ کرم پروڈکٹ کا نام اور مقدار بتائیں تاکہ فروخت درج ہو سکے۔")
    if cmd.customer_options:
        return _ask_which(intent, cmd.customer_options)
    c = cmd.customer
    if c and _name_split(cmd.tokens, c):
        return _one_person_only(intent, c)
    other = _another_person(cmd.name_words, c, cmd.customers)
    if other:
        return _one_at_a_time(intent, c, other)
    buyer = None if c else cmd.named_buyer()  # "Tariq ko ..." when there is no customer called Tariq
    if is_credit and not c:
        if buyer:
            return _result(intent, f"⚠️ '{buyer}' نام کا کوئی کسٹمر نہیں ملا۔ پہلے کسٹمر بنائیں یا پورا نام بولیں۔ "
                                   f"(No customer called '{buyer}'. Add them first or say the full name.)",
                           follow_up_prompt="ASK_NAME")
        return _result(intent, "کس کسٹمر کے کھاتے میں لکھنا ہے؟ (Whose khata should this go on?)", follow_up_prompt="ASK_NAME")

    subtotal, items = 0.0, []
    for p, qty, _ in li.lines:
        stock = float(p.get("current_stock", 0) or 0)
        unit = p.get("unit", "kg")
        if qty <= 0:
            return _result(intent, "⚠️ مقدار صفر سے زیادہ ہونی چاہیے۔ (The quantity must be more than zero.)")
        if qty > stock + 1e-9:
            return _result(intent, f"⚠️ {p['name']} کا اسٹاک صرف {stock:g} {unit} ہے۔ (Only {stock:g} {unit} of {p['name']} in stock.)")
        subtotal += qty * _price(p)
        items.append(f"{_fmt_qty(qty)} {unit} {p['name']}")
    subtotal = round(subtotal, 2)
    discount = _discount_from(cmd.tokens, subtotal) + li.rounding
    note = ""
    one_line = len(li.lines) == 1 and not li.worth_used
    rate = _unit_rate(cmd.tokens) if one_line else None
    skip: Set[int] = set(range(rate[2], rate[3] + 1)) if rate else set()
    paid, paid_at = _paid_now(cmd.tokens, skip)
    if paid_at is not None:
        skip.add(paid_at)
    stated = 0.0
    if one_line and rate:  # "140 rupay kilo": the price is the rate times the quantity
        p, qty, _ = li.lines[0]
        per = _to_product_units(1.0, rate[1], _unit_name(p.get("unit") or "")) if rate[1] else 1.0
        stated = round(qty * rate[0] / per, 2) if per else 0.0
    elif one_line:
        stated = _stated_price(cmd.tokens, skip)
    if stated > 0 and stated < subtotal - discount:
        discount = subtotal - stated  # a lower price agreed with the customer is a discount
    elif stated > subtotal - discount + 0.5:
        note = (f" (آپ نے {_rs(stated)} کہا، لسٹ قیمت {_rs(subtotal - discount)} ہے)"
                f" (You said {_rs(stated)}; the list price is {_rs(subtotal - discount)}.)")
    discount = round(max(0.0, discount), 2)
    if discount > subtotal:
        return _result(intent, f"⚠️ رعایت ({_rs(discount)}) بل ({_rs(subtotal)}) سے زیادہ ہے۔ "
                               f"(The discount is more than the bill.)")
    total = round(subtotal - discount, 2)

    # Money paid now: all of it (cash or a wallet), part of it (the rest on the khata), or none (khata).
    method = "credit" if is_credit else cmd.wallet
    left = 0.0 if paid else _left_on_khata(cmd.tokens)
    if not paid and 0 < left < total:
        paid = round(total - left, 2)
    change = 0.0
    if paid > 0:
        if paid < total - 0.005:
            if not c:
                return _result(intent, f"{_rs(paid)} ابھی ملے، باقی {_rs(total - paid)} کس کسٹمر کے کھاتے میں لکھنا ہے؟ "
                                       f"({_rs(paid)} paid now; whose khata should the other {_rs(total - paid)} go on?)",
                               follow_up_prompt="ASK_NAME")
            method = "partial"
        elif c and (paid > total + 0.005 or is_credit):
            return _result(intent, f"⚠️ بل {_rs(total)} ہے اور آپ نے {_rs(paid)} وصولی کہی۔ فروخت اور کھاتے کی ادائیگی الگ الگ بولیں۔ "
                                   f"(The bill is {_rs(total)} but you said {_rs(paid)} was paid. Say the sale and the "
                                   f"khata payment separately.)")
        else:
            method, change = cmd.wallet, round(paid - total, 2)
    is_credit = method == "credit"
    on_khata = total if is_credit else round(total - paid, 2) if method == "partial" else 0.0
    if (on_khata > 0 and c and cmd.role != "owner" and float(c.get("credit_limit") or 0) > 0
            and float(c.get("balance_due", 0) or 0) + on_khata > float(c["credit_limit"])):
        return _result(intent, f"⚠️ {c['name']} کی ادھار حد (Rs. {float(c['credit_limit']):.0f}) سے زیادہ ہو جائے گا، صرف مالک منظور کر سکتا ہے۔ "
                               f"(This goes over {c['name']}'s credit limit; only the owner can allow it.)")
    cust_name = c["name"] if c else "Walk-in Customer"
    if buyer:
        note += (f" ('{buyer}' نام کا کسٹمر نہیں ملا، یہ واک اِن فروخت ہو گی۔)"
                 f" ('{buyer}' is not a customer; this is recorded as a walk-in sale.)")
    if change >= 0.5:
        note += f" (کسٹمر کو {_rs(change)} بقایا واپس کریں۔) (Give back {_rs(change)} change.)"
    entities: Dict[str, Any] = {"items": items, "customer": cust_name, "payment_method": method, "estimated_total": total,
                                "discount": discount}
    if paid > 0:
        entities["paid_now"] = paid
    # the cents that make a Rs.-worth line cost exactly what was said ("500 ke chawal") are not shown as a discount
    disc_text = f" (رعایت: {_rs(discount)})" if discount - li.rounding >= 0.5 else ""
    what = f"{', '.join(items)} ({_rs(total)}{disc_text})"
    if is_credit:
        confirm = f"{cust_name} کے کھاتے ({method.upper()}) میں {what} ادھار درج کریں؟{note}"
    elif method == "partial":
        confirm = (f"{cust_name} کے لیے {what}: {_rs(paid)} ابھی ({cmd.wallet.upper()})، {_rs(on_khata)} کھاتے میں ادھار۔ "
                   f"درج کریں؟ ({_rs(paid)} paid now, {_rs(on_khata)} on the khata.){note}")
    else:
        confirm = f"{cust_name} ({method.upper()}) کے لیے {what} فروخت ریکارڈ کریں؟{note}"
    plan = {"customer_id": c["id"] if c else None, "method": method, "discount": discount, "total": total,
            "lines": [[_pid(p), q] for p, q, _ in li.lines]}
    if method == "partial":
        plan.update(paid_now=paid, wallet=cmd.wallet)

    async def write():
        order = await create_order(OrderCreate(
            line_items=[OrderLineItem(product_id=_pid(p), quantity=q) for p, q, _ in li.lines],
            discount=discount, payment_method=method,
            amount_paid_now=0.0 if is_credit else paid if method == "partial" else total,
            wallet=cmd.wallet if method == "partial" else None,
            customer_id=c["id"] if c else None, client_id=cmd.client_id,
        ), created_by=cmd.user.get("_id"), allow_over_limit=cmd.role == "owner")
        saved = float(order.get("total_amount", total) or 0)
        khata = f" ({c['name']} کے کھاتے میں {_rs(on_khata)} درج)" if c and on_khata > 0 else ""
        return (f"✅ فروخت کا آرڈر مکمل ہوا{khata}! آئٹمز: {', '.join(items)}۔ کل بل: {_rs(saved)}{disc_text}۔",
                dict(entities, estimated_total=saved, order_id=order.get("id")))

    return await _finish(cmd, intent, entities, confirm, plan, write)


async def _generate_bill(cmd: _Cmd) -> Dict[str, Any]:
    intent = "generate_bill"
    from app.services.order_service import get_orders
    own_only = cmd.role == "employee"
    orders = await get_orders(limit=200, created_by=cmd.user.get("_id") if own_only else None)
    if cmd.customer:
        orders = [o for o in orders if o.get("customer_id") == cmd.customer["id"]]
    if not orders:
        return _result(intent, "⚠️ کوئی بل نہیں ملا۔ (No bill found.)")
    o = orders[0]  # newest first
    label = o.get("invoice_no") or str(o["id"])[:8]
    entities = {"order_id": o["id"], "invoice_no": o.get("invoice_no"), "total": o.get("total_amount", 0.0),
                "customer": o.get("customer_name"), "invoice_url": f"/api/invoice/{o['id']}/pdf"}
    return _result(intent, f"🧾 بل نمبر {label} — کل Rs. {o.get('total_amount', 0.0):.0f}۔ پی ڈی ایف کھولنے یا بھیجنے کے لیے بٹن دبائیں۔", entities)


_HANDLERS: Dict[str, Callable[[_Cmd], Awaitable[Dict[str, Any]]]] = {
    "whatsapp_reminder": _whatsapp_reminder, "call_customer": _call_customer, "run_report": _run_report,
    "supplier_payment": _supplier_payment, "add_expense": _add_expense, "calculate_change": _calculate_change,
    "record_payment": _record_payment, "check_balance": _check_balance, "add_customer": _add_customer,
    "update_customer": _update_customer,
    "add_product": _add_product, "restock_list": _restock_list, "check_price": _check_price,
    "add_stock": _add_stock, "check_stock": _check_stock, "mark_attendance": _mark_attendance,
    "pay_salary": _pay_salary, "create_order": _create_order, "generate_bill": _generate_bill,
}

_UNSURE_REPLY = "⚠️ کمانڈ واضح نہیں تھی، براہ کرم دوبارہ بولیں یا ٹچ اسکرین استعمال کریں۔ (Please say that again or use the touch screen.)"
_HELP_REPLY = (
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
_BLOCK_REPLIES = {
    "not": "🚫 جملے میں 'نہیں / مت' ہے، اس لیے کچھ درج نہیں کیا۔ درج کرنا ہو تو سیدھا بولیں۔ "
           "(The command says 'not', so nothing was recorded. Say it plainly to record it.)",
    "question": "❓ یہ سوال لگتا ہے، اس لیے کچھ درج نہیں کیا۔ درج کرنا ہو تو سیدھا بولیں، مثلاً 'Ali ne 500 diye'۔ "
                "(This sounds like a question, so nothing was recorded.)",
    "future": "🕒 یہ آئندہ کی بات لگتی ہے، اس لیے ابھی کچھ درج نہیں کیا۔ جب ہو جائے تب بولیں۔ "
              "(This sounds like something for later, so nothing was recorded yet.)",
    "request": "⚠️ یہ مانگنے کی بات لگتی ہے، دینے یا لینے کی نہیں، اس لیے کچھ درج نہیں کیا۔ "
               "(This sounds like someone asking for it, not a payment or sale, so nothing was recorded.)",
}


# An English question starts with one of these, or says 'how much' / 'how many' ("did Ali pay 500"). Not 'do',
# 'is' or 'are': in Roman Urdu they are 'give' / 'two', 'this' and 'hey' ("do kilo cheeni do", "is mahine ka kharcha").
_EN_QUESTION_START = set("what whats how which who whose when why does did has".split())


def _blocked(tokens: List[str]) -> Optional[str]:
    """Why a money or stock command must not be recorded: a 'not', a question, a request ('maange') or a
    promise or condition ('dega', 'agar')."""
    words = set(tokens)
    if words & _NEGATION:
        return "not"
    pairs = set(zip(tokens, tokens[1:]))
    if (words & _QUESTION or (tokens and tokens[0] in _EN_QUESTION_START | {"کیا"})
            or pairs & {("how", "much"), ("how", "many")}):
        return "question"
    if words & _REQUEST_WORDS:
        return "request"
    if words & _FUTURE or words & _CONDITIONAL or any(
            (a in ("dena", "deni", "dene", "دینا", "دینی", "دینے") and b in ("hai", "hain", "he", "ہے", "ہیں"))
            or (a in ("dene", "دینے") and b in ("wala", "wali", "wale", "والا", "والی", "والے"))
            or (a in _LATER_WORDS and b in (_IN_WORDS | {"me"})) for a, b in pairs):
        return "future"
    return None


def _tokens_to_check(tokens: List[str], intent: str) -> List[str]:
    """The words that decide a block: in a sale 'paise baad mein dega' only says it goes on the khata, and in
    a payment 'baqi kal dega' is about the rest; neither makes the sale or payment itself a promise."""
    span = (_pay_later_span(tokens) if intent == "create_order"
            else _rest_later_span(tokens) if intent == "record_payment" else None)
    return tokens[:span[0]] + tokens[span[1] + 1:] if span else tokens


def _salary_answer(result: Dict[str, Any]) -> str:
    """A question about a salary answered from payroll, without paying anything."""
    e = result.get("entities") or {}
    if not result.get("needs_confirmation") or not e.get("month"):
        return result.get("reply") or _BLOCK_REPLIES["question"]  # already paid, not finalized, which employee
    ur, en = _month_label(e["month"])
    who, amount = e.get("person", ""), float(e.get("amount") or 0)
    return (f"💰 {who} کی {ur} کی تنخواہ {_rs(amount)} ہے، ابھی ادا نہیں ہوئی۔ ادا کرنی ہو تو بولیں '{who} ki tankhwah de do'۔ "
            f"({who}'s salary for {en} is {_rs(amount)} as in Payroll, not paid yet.)")


_PRICE_WORDS = set("rate price qeemat keemat qimat ریٹ قیمت".split())
_SELL_WORDS = set("becho bech bechna bechdo sell give dena dijiye dijie دینا دیجیے بیچو بیچ".split())
_OWE_WORDS = set("dena dene deni dain owe owes owed due دینا دینے دینی".split())
_ME_WORDS = set("mujhe mujhay mujhko mujhay hamein humein hamain مجھے ہمیں".split())
_ASK_WORDS = set("what whats how tell show who kaun kon kis کون کس".split())  # "what does Ali owe", "kis ka udhaar"
_UDHAAR = {"udhaar", "udhar", "ادھار"}
_SUPPLIER_WORDS = set("supplier suppliers dealer dealers wholesaler wholesalers company companies سپلائر سپلائرز ڈیلر "
                      "کمپنی".split())
_WE_OWE = set("i we mujhe mujhay humein hamein hum maine humne میں مجھے ہمیں ہم".split())  # what the shop owes


def _route(cmd: _Cmd, predicted: str, low_confidence: bool, raw_text: str) -> Tuple[str, bool]:
    """Corrects the classifier where the people, products and amounts in the command settle the
    question, and reads what it was unsure of from them. A wrong guess here can only lead to a
    proposal the user sees and confirms, or to an explanation; nothing is written."""
    li = _line_items(cmd.tokens, cmd.products)
    words = cmd.words
    named_customer = bool(cmd.customer or cmd.customer_options)
    from_person = _from_person(cmd.tokens)
    category = any(words & vocab for _, vocab in _EXPENSE_CATEGORIES)
    emp, emp_options = _match_person(cmd.name_words, set(), cmd.employees)
    gone, _ = _match_person(cmd.name_words, set(), cmd.inactive_employees)
    staff_named = bool(emp or emp_options or gone)
    asks = cmd.says(_QUESTION | _SHOW_WORDS | _ASK_WORDS)

    # A known customer's phone, address, limit or category with its new value ("Ali ka number 0300... likh do").
    if _changes_a_customer(cmd, bool(li.lines)):
        return "update_customer", False
    # A new customer, whose details can sound like a sale or a payment ("naya customer Usman pehle ka udhaar 1500").
    if not li.lines and not cmd.says(_GAVE_WORDS | _QUESTION) and _says_new_customer(cmd.tokens, named_customer):
        return "add_customer", False
    # The whole khata paid ("Ali ne poora hisaab chuka diya") or part of it let go ("Ali ka 200 maaf kar do"):
    # the payment handler proposes the balance, or explains that a khata is not lowered without money.
    if (named_customer and not li.lines and predicted in ("unknown", "check_balance", "record_payment", "create_order")
            and (_pays_whole_khata(cmd) or _taken_off(cmd.tokens) > 0)):
        return "record_payment", False
    # Goods given on the khata with only their worth ("Ali ko 500 ka saman udhaar diya") are a sale whose items
    # are asked for, not a question about the balance.
    if (predicted in ("unknown", "check_balance") and named_customer and not li.lines and cmd.amount > 0
            and not from_person and words & (_GIVE_WORDS | _GAVE_WORDS | {"di", "دی"})
            and words & (_CREDIT_WORDS | _GOODS_WORDS)):
        return "create_order", False
    # What the shop owes its suppliers, with none named: "mujhe kitna dena hai", "how much do I owe",
    # "sab suppliers ka balance". Answered with the total owed (never what the customers owe the shop).
    if (predicted in ("unknown", "check_balance", "supplier_payment", "add_customer") and not li.lines
            and cmd.amount <= 0 and not named_customer and not cmd.supplier and not cmd.supplier_options
            and _asks_what_shop_owes(cmd) and (asks or words & _BALANCE_WORDS)):
        return "check_balance", False
    # How much a known customer or supplier owes, asked when the model is unsure or took it for a price:
    # "Hamza Traders ka kitna dena hai", "what does Ali owe", "what is noors balance".
    if (predicted in ("unknown", "check_price") and not li.lines and cmd.amount <= 0 and asks
            and words & (_KHATA_WORDS | _BALANCE_WORDS | _OWE_WORDS)
            and (named_customer or cmd.supplier or cmd.supplier_options)):
        return "check_balance", False
    # The khatas asked about with no one known named: "what is the total udhaar", "market mein kitna udhaar hai",
    # "what is sajid's balance". The balance handler gives everyone's total or says the name was not found.
    if (predicted == "unknown" and not li.lines and cmd.amount <= 0 and asks and not staff_named
            and words & (_BALANCE_WORDS | _UDHAAR | {"owe", "owes", "owed"})
            and not words & (_STOCK_NOUNS | _SALARY_WORDS | _ADVANCE_WORDS | _EXPENSE_WORDS | _WE_OWE)
            and not _report_period(cmd.tokens)):
        return "check_balance", False
    # Someone's phone number, asked when the model is unsure: "Ali ka number kya hai", "Hamza Traders ka number".
    if (predicted in ("unknown", "check_balance") and not li.lines and cmd.amount <= 0 and not cmd.phones
            and words & _PHONE_WORDS and (named_customer or cmd.supplier or cmd.supplier_options)):
        return "call_customer", False
    # Money from a known customer, said when the model is unsure: "Ali ne kal tak ka sara udhaar 1200 de diya".
    if (predicted == "unknown" and cmd.customer and from_person and cmd.amount > 0 and not li.lines
            and words & (_GAVE_WORDS | _REPAY_WORDS) and not words & _TO_WORDS):
        return "record_payment", False
    # A known customer's khata (read-only): "Ali ka khata batao", "Raza ka khata" (not a new customer).
    if (predicted in ("unknown", "check_balance") and named_customer and not li.lines
            and (words & _KHATA_WORDS or any(ph in raw_text.lower() for ph in _STATEMENT_PHRASES))):
        return "check_balance", False
    if predicted == "add_customer" and named_customer and not cmd.says(_NEW_WORDS):
        return "check_balance", False
    # "total balance of all customers", "how much do all customers owe": the khatas asked about, not a new customer.
    if (predicted == "add_customer" and not cmd.says(_NEW_WORDS) and not cmd.phones and cmd.amount <= 0
            and words & (_BALANCE_WORDS | _OWE_WORDS | _UDHAAR)):
        return "check_balance", False
    # "noor paid 200 today": a customer named before 'paid' paid the shop; never a shop expense. Not when the
    # name fits a member of staff as well ("Bilal paid 200" with Bilal Ahmed and Bilal Cashier).
    if (predicted in ("add_expense", "unknown") and cmd.customer and not category and cmd.amount > 0 and not li.lines
            and not words & _TO_WORDS and _named_before_paid(cmd.tokens, cmd.customer)
            and _top_score(cmd.name_words, cmd.phones, cmd.customers)
            > _top_score(cmd.name_words, set(), cmd.employees + cmd.inactive_employees)):
        return "record_payment", False
    # Change to give back: "customer ne 5000 diye bill 3200 hai", "500 ka note 230 ka saman".
    if (predicted in ("unknown", "add_customer", "record_payment", "create_order") and not named_customer
            and not category and not li.lines and words & (_NOTE_WORDS | _BILL_WORDS)
            and len(_number_runs(cmd.tokens)) >= 2):
        return "calculate_change", False
    # Money from someone ("Haji sahab ne 1000 diye") is a customer paying, not a supplier being paid.
    cust_top = _top_score(cmd.name_words, cmd.phones, cmd.customers)
    sup_top = _top_score(cmd.name_words, cmd.phones, cmd.suppliers)
    if predicted == "supplier_payment" and from_person and not words & _TO_WORDS and named_customer and cust_top >= sup_top:
        return "record_payment", False
    # Money to a supplier: "Hamza ko 5000 ada kiye", "Al-Noor ko 2000 jazzcash se diye".
    if (predicted in ("unknown", "record_payment", "create_order") and words & _TO_WORDS and not from_person
            and cmd.amount > 0 and not li.lines and sup_top > cust_top):
        return "supplier_payment", False
    if (predicted == "unknown" and cmd.supplier and sup_top > cust_top and cmd.amount > 0 and not li.lines
            and not from_person and (cmd.says({"ada", "adaa", "ادا"}) or _paid_before_name(cmd.tokens, cmd.supplier))):
        return "supplier_payment", False  # "paid Hamza Traders 5000" (but "Hamza Traders paid 5000" is money in)
    # Staff: an advance or a salary ("Bilal ko 5000 advance do"), or attendance ("Bilal late aaya", "Imam Din aaya",
    # an employee's own "main aa gaya hoon"); never when goods or an amount are named ("Ali aaya, 500 de gaya").
    if (staff_named and cmd.says(_ADVANCE_WORDS | _SALARY_WORDS)
            and predicted in ("unknown", "record_payment", "add_expense", "supplier_payment", "create_order")):
        return "pay_salary", False
    attends = cmd.says(_ATTEND_WORDS) or _is_arrival(cmd.tokens)
    if (attends and not li.lines and cmd.amount <= 0 and predicted in ("unknown", "add_stock", "create_order", "record_payment")
            and (staff_named or (cmd.role == "employee" and cmd.says(_SELF_WORDS)))):
        return "mark_attendance", False
    # "Bilal paid 200 today": an amount paid is a payment, never attendance.
    if predicted == "mark_attendance" and cmd.amount > 0 and cmd.says(_PAY_WORDS | _GAVE_WORDS | _REPAY_WORDS):
        return "record_payment", False
    # Money that came from a customer: "Ali ka 500 aa gaya", "Ali ki payment aa gayi 500".
    if (predicted == "unknown" and cmd.customer and cmd.amount > 0 and _is_arrival(cmd.tokens) and not li.lines
            and not words & _TO_WORDS):
        return "record_payment", False
    # "علی کو 500 کیش سے دیے" when the model is unsure: money given to a customer gets its answer (it is
    # never saved) instead of "say again". Only without "ne"/"se", so the handler can only explain.
    if (predicted == "unknown" and words & (_GAVE_WORDS | _GIVE_WORDS) and not from_person and not li.lines
            and _gives_money(cmd)):
        return "record_payment", False
    # Goods with their quantity in a "payment" ("Ali ko 5 kilo cheeni di 500 diye baqi udhaar",
    # "Ali ne 2 kilo cheeni ke 300 diye") are a sale, paid in full or in part.
    if predicted == "record_payment" and li.spoken() and not cmd.says(_RETURN_WORDS):
        return "create_order", False
    # "15000 ka kharcha salary mein likho": a salary, which goes through payroll (UC-07, Table 4.16). As a
    # plain expense, payroll would pay it again at the end of the month.
    if predicted == "add_expense" and words & _SALARY_WORDS:
        return "pay_salary", low_confidence
    # A customer who came and took goods is a sale ("Ali aaya aur 2 kilo cheeni le gaya"), not stock arriving.
    if predicted == "add_stock" and named_customer and _took_away(cmd.tokens):
        return "create_order", False
    # Asking to see stock ("چینی کا اسٹاک بتاؤ") is a stock check, not an addition; also when the model is
    # unsure and a product and the word stock are named ("Surf ka stock batao").
    if (predicted == "add_stock" and not _says_add_stock(cmd.tokens)
            and (cmd.says(_SHOW_WORDS) or _blocked(cmd.tokens) == "question")):
        return "check_stock", False
    if (predicted == "unknown" and li.lines and not li.spoken() and words & _STOCK_NOUNS and not named_customer
            and not _says_add_stock(cmd.tokens) and (cmd.says(_SHOW_WORDS) or _blocked(cmd.tokens) == "question")):
        return "check_stock", False
    # Goods and their quantity with no word for adding to stock ("ek darjan ande") are a sale, shown to confirm.
    if (predicted == "add_stock" and not _says_add_stock(cmd.tokens) and not _lowers_stock(cmd.tokens) and li.spoken()
            and not words & (_STOCK_NOUNS | {"set", "سیٹ"}) and _blocked(cmd.tokens) != "question"):
        return "create_order", False
    # Goods put into stock with no buyer, money or giving said ("50 kilo cheeni jama karo") are not a sale.
    if (predicted in ("create_order", "unknown") and not named_customer and li.spoken() and cmd.says(_STOCK_IN_WORDS)
            and cmd.amount <= 0 and not cmd.says(_GIVE_WORDS | _GAVE_WORDS | _BILL_WORDS | {"di", "دی", "becho", "bech", "sell"})
            and not _took_away(cmd.tokens)):
        return "add_stock", False
    # "cheeni 2 kilo kam hai", "kaun sa maal khatam hai": stock running short is shown, never sold or added.
    if (predicted in ("unknown", "create_order", "add_stock") and _says_short(cmd.tokens) and not named_customer
            and cmd.amount <= 0 and not _says_give(cmd.tokens)):
        if li.lines:
            return "check_stock", False
        if words & _STOCK_NOUNS:
            return "restock_list", False
    # "aaj ka kharcha kitna hai": a question about expenses is answered by the report.
    if (predicted in ("unknown", "add_expense") and cmd.amount <= 0 and cmd.says(_EXPENSE_WORDS)
            and (cmd.says(_QUESTION) or cmd.says(_SHOW_WORDS))):
        return "run_report", False
    # Goods broken, spoiled or stolen ("2 anday toot gaye"): the stock handler explains how to write them off.
    if (predicted in ("create_order", "unknown") and li.spoken() and cmd.says(_LOSS_WORDS) and not named_customer
            and not _says_give(cmd.tokens) and cmd.amount <= 0):
        return "add_stock", False
    # A utility, rent or running cost with its amount ("paani ka bill 900") is an expense, never a bill to print.
    if predicted == "generate_bill" and category and cmd.amount >= 10 and not named_customer and not li.lines:
        return "add_expense", False
    # Goods coming back ("2 kilo cheeni wapas aayi") are a return: the sale handler says where returns go.
    if predicted in ("add_stock", "unknown") and li.spoken() and cmd.says(_RETURN_WORDS) and not named_customer:
        return "create_order", False
    if predicted != "unknown":
        return predicted, low_confidence

    # The classifier was unsure: what the command names decides.
    unit_said = any(t in _UNIT_OF for t in cmd.tokens)
    if category and cmd.amount >= 10 and not (li.lines and unit_said):  # "bijli ka bill 2000", "chai 200"
        return "add_expense", False
    if li.spoken():
        if ((_lowers_stock(cmd.tokens) and not _says_give(cmd.tokens))  # "2 ande do, purane toot gaye the" is a sale
                or (_is_arrival(cmd.tokens) and not _took_away(cmd.tokens))):
            return "add_stock", False  # "2 bori atta aayi hai"; "5 kilo cheeni kharab ho gayi" is explained there
        if cmd.says(_QUESTION) or cmd.says(_PRICE_WORDS):  # "2 kilo cheeni kitne ki hai"
            return "check_price", False
        return "create_order", False  # "2 sabun do", "cheeni 2", "2 کلو چینی 1 کلو چاول دو"
    if (low_confidence and li.lines and cmd.says(_GIVE_WORDS | _SELL_WORDS) and not cmd.says(_QUESTION | _PRICE_WORDS)
            and not cmd.says(_ME_WORDS)):  # "50 wala sabun do": one, shown to confirm ("mujhe chai pila do" is not a sale)
        return "create_order", False
    if li.problems and _says_give(cmd.tokens) and not cmd.says(_ME_WORDS):  # "100 ka sabun do": the sale explains why not
        return "create_order", False
    if words & _EARN_WORDS and not named_customer:  # "aaj kitna kamaya"
        return "run_report", False
    if words & _STOCK_NOUNS and words & _LOW_WORDS:  # "kaun sa maal kam hai"
        return "restock_list", False
    return predicted, low_confidence


def _refused(intent: str, raw_text: str) -> Dict[str, Any]:
    return _result(intent, "⛔ یہ کمانڈ صرف دکان کے مالک کے لیے ہے۔ (This command is for the shop owner only.)",
                   {}, raw_text=raw_text, refused=True)


def _apply_context(text: str, context: Optional[Dict[str, Any]]) -> str:
    """A short answer to a follow-up question, completed with what the client remembered.
    Used only when the remembered values are there: nothing is filled in from defaults."""
    if not context or not context.get("pending_intent"):
        return text

    def val(key: str) -> str:
        return re.sub(r"\s+", " ", str(context.get(key) or "")).strip()[:60]

    pending = context["pending_intent"]
    if pending == "ASK_CUSTOMER_FOR_PAYMENT" and val("amount"):
        return f"{text} ne {val('amount')} rupay diye"
    if pending == "ASK_PRODUCT_FOR_SALE" and val("customer"):
        return f"{val('customer')} ko {text} becho"
    if pending == "ASK_QUANTITY" and val("product"):
        who = f"{val('customer')} ko " if val("customer") else ""
        return f"{who}{text} {val('product')} becho"
    return text


async def classify_and_execute_intent(
    text: str,
    context: Optional[Dict[str, Any]] = None,
    user: Optional[Dict[str, Any]] = None,
    execute: bool = False,
    action_id: Optional[str] = None,
    expected_plan: Optional[Dict[str, Any]] = None,
    expected_intent: Optional[str] = None,
) -> Dict[str, Any]:
    """Understands a voice or typed command. With execute=False it only proposes a change
    (with its plan); with execute=True it carries out the plan that was confirmed, or raises
    VoiceActionChanged when the command no longer gives that plan."""
    raw_text = _apply_context(_clean_text(text), context)
    # Misheard or regional product words ("chawl", "chaawl") are read as the shop's own words first (22 Dec 2026)
    products = await get_products()
    customers = await get_customers()
    staff = await get_employees()
    from app.services.product_matcher import correct_text
    people = [w for r in customers + staff for w in _name_tokens(r.get("name") or "")]
    raw_text, _, _ = correct_text(raw_text, products, people)
    cmd = _Cmd(raw_text, user, execute, action_id, expected_plan)
    can_answer = (context or {}).get("can_answer")
    if isinstance(can_answer, list):  # sent by the app from build 7; older apps get no detail questions
        cmd.can_answer = {kind for kind in can_answer if isinstance(kind, str)}

    predicted, confidence = predict_intent(_expand_digit_multipliers(raw_text))
    low_confidence = confidence < CONFIDENCE_THRESHOLD
    if low_confidence:
        predicted = "unknown"

    from app.services.inventory_service import get_suppliers
    cmd.products = products
    cmd.name_words = _people_words(cmd.tokens, cmd.products)
    cmd.customers = customers
    cmd.employees = [e for e in staff if e.get("active", True)]
    cmd.inactive_employees = [e for e in staff if not e.get("active", True)]
    cmd.suppliers = await get_suppliers()
    cmd.name_words |= _possessive_names(cmd.name_words, cmd.customers + staff + cmd.suppliers)
    cmd.customer, cmd.customer_options = _match_person(cmd.name_words, cmd.phones, cmd.customers)
    cmd.supplier, cmd.supplier_options = _match_person(cmd.name_words, cmd.phones, cmd.suppliers)
    predicted, low_confidence = _route(cmd, predicted, low_confidence, raw_text)

    intent = predicted if predicted in _HANDLERS else "unknown"
    if execute and expected_intent and intent != expected_intent:
        raise VoiceActionChanged()
    if cmd.role == "employee" and intent not in EMPLOYEE_INTENTS:
        result = _refused(intent, raw_text)
    elif intent == "unknown":
        result = _result("unknown", _UNSURE_REPLY if low_confidence else _HELP_REPLY, {"raw_text": raw_text})
    else:
        reason = None
        if intent in _BLOCKABLE:
            reason = _blocked(_tokens_to_check(cmd.tokens, intent))
        elif intent == "mark_attendance":  # "nahi aaya" is an absence, but a question or a promise is not
            reason = _blocked([t for t in cmd.tokens if t not in _NEGATION])
        if reason and execute:
            raise VoiceActionChanged()
        cmd.execute = execute and not reason
        result = await _HANDLERS[intent](cmd)
        if reason:
            reply = _BLOCK_REPLIES[reason]
            if intent == "pay_salary" and reason == "question":  # "Bilal ki tankhwah kitni bani"
                reply = _salary_answer(result)
            result.update(reply=reply, needs_confirmation=False, confirm_message=None, plan=None, follow_up_prompt=None)

    if execute and not result.get("done"):
        if result.get("refused"):
            raise PermissionError(result["reply"])
        raise VoiceActionChanged(result.get("reply", ""))
    if result["intent"] not in MUTATING_INTENTS:
        result["needs_confirmation"] = False
    result.setdefault("raw_text", raw_text)
    result["raw_text"] = raw_text
    result["confidence"] = round(confidence, 3)
    if not result.get("phone_url"):
        result["phone_url"] = result["entities"].get("phone_url")
    result["ok"] = _succeeded(result)
    return result


# Replies that start with one of these say why nothing was done (a warning, refusal, block or question).
_PROBLEM_MARKS = ("⚠", "⛔", "🚫", "❓", "↩", "📦", "🕒")


def _succeeded(result: Dict[str, Any]) -> bool:
    """Did the command do what was asked: an answer given, a change ready to confirm, or a change saved?"""
    if result.get("done") or result.get("needs_confirmation"):
        return True
    if result["intent"] == "unknown" or result.get("refused") or result.get("follow_up_prompt"):
        return False
    return not str(result.get("reply") or "").lstrip().startswith(_PROBLEM_MARKS)
