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
MUTATING_INTENTS = {"supplier_payment", "add_expense", "record_payment", "add_customer", "add_product",
                    "add_stock", "mark_attendance", "pay_salary", "create_order"}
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
    79: "unasi unnasi اناسی", 80: "assi assee eighty اسی", 81: "ikyasi اکیاسی", 82: "bayasi بیاسی", 83: "tirasi تراسی",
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
    100_000: "lakh laakh lac لاکھ", 10_000_000: "crore karor karod kror کروڑ",
})
_RUN_ONLY_MULTIPLIERS = {"so", "س"}  # count only straight after a number ("5 so", "5 س")
_MODIFIERS: Dict[str, float] = _words({
    0.5: "saarhe sarhe saade sade ساڑھے", 0.25: "sawa sava سوا", -0.25: "pone paune pona پونے",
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
_WORTH = set("ki ka ke کی کا کے".split())
_TIME = set("din dino dinon roz mahine mahina maheene hafte hafta saal sal ghante ghanta minute minat baje tarikh "
            "tareekh day days week weeks month months year years hour hours دن دنوں روز مہینے مہینہ ہفتے ہفتہ سال "
            "گھنٹے گھنٹہ منٹ بجے تاریخ".split())
_BALANCE_WORDS = set("baqi baki baaqi baqaya bakaya baqaaya balance pending reh rehte بقایا بقایہ باقی".split())
_DISCOUNT_WORDS = set("discount riayat riyayat rayat kam chhoot chhot off رعایت کم چھوٹ".split())
_PERCENT = set("% percent fisad feesad فیصد".split())
_IN_WORDS = {"mein", "main", "میں"}
_FROM_WORDS = {"se", "سے"}

_UNIT_OF: Dict[str, str] = _words({
    "kg": "kg kilo kilos kgs kilogram kilograms کلو کیلو کلوگرام", "gram": "gram grams gm gms graam گرام",
    "litre": "litre liter litres liters ltr لیٹر", "ml": "ml millilitre milliliter",
    "piece": "piece pieces pc pcs adad dana daana nag دانہ دانے عدد نگ", "dozen": "dozen darjan darjun درجن",
    "packet": "packet packets pkt paket pack پیکٹ", "bori": "bori boriyan bag بوری بوریاں",
    "box": "box dabba dabbe ڈبہ ڈبے ڈبا", "bottle": "bottle botal بوتل", "paao": "paao pao paav پاؤ پاو",
})
_MASS = {"kg": 1.0, "gram": 0.001, "paao": 0.25, "bori": 50.0}  # 1 bori = 50 kg, 1 paao = a quarter
_VOLUME = {"litre": 1.0, "ml": 0.001, "paao": 0.25}
_COUNT = {"piece": 1.0, "dozen": 12.0}
_BASE_FACTOR = {"gram": 0.001, "ml": 0.001, "paao": 0.25, "dozen": 12.0, "bori": 50.0}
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
# Roman spelling -> Urdu spelling of product words, so "cheeni" matches a product named "چینی".
_PRODUCT_WORDS = {
    "cheeni": "چینی", "chini": "چینی", "chawal": "چاول", "chaawal": "چاول", "atta": "آٹا", "aata": "آٹا", "tel": "تیل",
    "ghee": "گھی", "ghi": "گھی", "patti": "پتی", "pati": "پتی", "chai": "چائے", "chaye": "چائے", "daal": "دال",
    "dal": "دال", "masoor": "مسور", "chana": "چنا", "channa": "چنا", "moong": "مونگ", "mash": "ماش", "doodh": "دودھ",
    "sabun": "صابن", "anday": "انڈے", "ande": "انڈے", "anda": "انڈا", "namak": "نمک", "besan": "بیسن", "maida": "میدہ",
    "suji": "سوجی", "sooji": "سوجی", "haldi": "ہلدی", "mirch": "مرچ", "dhania": "دھنیا", "gur": "گڑ", "shakar": "شکر",
    "desi": "دیسی", "lipton": "لپٹن", "tapal": "ٹپال", "pan": "پان", "masala": "مسالہ", "biscuit": "بسکٹ",
    "dahi": "دہی", "makhan": "مکھن", "surf": "سرف", "gandum": "گندم", "sirka": "سرکہ", "achar": "اچار",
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
    "product item supplier dealer wholesaler ko ne ka ki ke se mein main par pe aur hai wala wali qeemat keemat qimat "
    "price rate rupay rupees rupaye rs paise paisay number phone fone mobile diye diya ada bheje payment kholo kholna "
    "khol open account register karna karen karein kijiye please plz zara ji jee sahab bhai naam name cheez saman "
    "samaan maal list store dukan shop fi per "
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
_EXPENSE_CATEGORIES = [
    ("utilities", set("bijli electricity utility gas pani water بجلی گیس پانی".split())),
    ("rent", set("rent kiraya kiraaya کرایہ".split())),
    ("operations", set("chai petrol maintenance safai cleaning مرمت چائے پٹرول صفائی".split())),
]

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


def _clean_text(text: str) -> str:
    """One spelling for the same letters, digits and spacing ('Rs.500' -> 'Rs 500', '۵۰۰' -> '500')."""
    t = unicodedata.normalize("NFKC", text or "")
    t = _MARKS.sub("", t).translate(_CHAR_FIX)
    t = "".join(str(unicodedata.digit(ch)) if ch.isdigit() and not ch.isascii() else ch for ch in t)
    t = re.sub(r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])", " ", t)  # "500rs" -> "500 rs", "5س" -> "5 س"
    t = re.sub(r"\b(rs|pkr)\s*\.", r"\1 ", t, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", t).strip()


def _normalize_phones(text: str) -> str:
    """'+92 300 1234567', '0300-1234567' -> '03001234567', one token."""
    return _PHONE.sub(lambda m: f"03{m.group(1)[1:]}{m.group(2)}", text)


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


def _amount_candidates(tokens: List[str]) -> List[Tuple[float, bool, int, int]]:
    """Numbers that can be money: not a quantity, a time, a balance left over, a discount or 'X mein se'."""
    out = []
    for value, s, e in _number_runs(tokens):
        money, nxt, nxt2 = _next_after(tokens, e)
        money = money or (s > 0 and tokens[s - 1] in _MONEY)
        if (nxt in _UNIT_OF or nxt in _TIME or nxt in _BALANCE_WORDS or nxt in _DISCOUNT_WORDS
                or nxt in _PERCENT or (nxt in _IN_WORDS and nxt2 in _FROM_WORDS)):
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
    return not (nxt in _WORTH or nxt in _TIME or nxt in _DISCOUNT_WORDS or nxt in _PERCENT
                or nxt in _BALANCE_WORDS or nxt in _IN_WORDS)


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
    return [w for w in _tokens(_clean_text(name))
            if w.isalpha() and len(w) >= 2 and w not in _PRODUCT_STOP and w not in _UNIT_OF]


def _expand_product_words(words: Set[str]) -> Set[str]:
    out = set(words)
    for w in words:
        if w in _PRODUCT_WORDS:
            out.add(_PRODUCT_WORDS[w])
        out.update(_PRODUCT_WORDS_URDU.get(w, ()))
    return out


def _product_score(words: Set[str], p: Dict[str, Any]) -> int:
    """Full name said: 100+; otherwise 10 per word of the name said; +1 when its kind ('cheeni') is said."""
    eng, urdu = _sig_words(p.get("name") or ""), _sig_words(p.get("urdu_name") or "")
    score = 0
    for ws in (eng, urdu):
        if ws and all(w in words for w in ws):
            score = max(score, 100 + len(ws))
    if not score:
        score = 10 * len({w for w in eng + urdu if w in words})
    own = set(eng + urdu)
    if any(keys & own and aliases & words for keys, aliases in _PRODUCT_GROUPS):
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


class _Lines:
    """Products in a command: what can be sold, what is unclear, and why."""

    def __init__(self) -> None:
        self.lines: List[List[Any]] = []  # [product, quantity in the product's unit, from a Rs. amount?]
        self.ambiguous: List[List[Dict[str, Any]]] = []
        self.problems: List[str] = []
        self.rounding = 0.0  # discount that makes a Rs.-worth line cost exactly the amount said
        self.worth_used = False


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
        qty, spoken = _quantity_and_unit(seg)
        from_worth = False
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
                qty = 1.0
        else:
            converted = _to_product_units(qty, spoken, unit)
            if converted is None:
                out.problems.append(
                    f"⚠️ {name} کا اسٹاک {unit} میں ہے، {spoken} میں نہیں۔ مقدار {unit} میں بولیں۔ "
                    f"({name} is stocked in {unit}, not {spoken}. Please say the quantity in {unit}.)")
                return True
            qty = converted
        qty = round(qty, 3)
        if unit in _WHOLE_UNITS and abs(qty - round(qty)) > 1e-9:
            out.problems.append(f"⚠️ {name} پورے {unit} میں بکتا ہے۔ ({name} is sold in whole {unit}s.)")
            return True
        pid = _pid(p)
        if pid in by_id:  # "2 kilo cheeni aur 3 kilo cheeni" = 5 kilo
            by_id[pid][1] = round(by_id[pid][1] + qty, 3)
            by_id[pid][2] = by_id[pid][2] or from_worth
        else:
            by_id[pid] = [p, qty, from_worth]
            out.lines.append(by_id[pid])
        return True

    segs = _segments(tokens)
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


def _match_person(words: Set[str], phones: Set[str],
                  records: List[Dict[str, Any]]) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    """(the one record named, []) or (None, the records that tie). Whole words only: 'Khalid' is not 'Ali'.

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
    if not scored:
        return None, []
    top = max(s for s, _ in scored)
    best = [r for s, r in scored if s == top]
    return (best[0], []) if len(best) == 1 else (None, best)


def _best_name_match(text: str, records: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Record whose name the text says (whole words; None when nothing or more than one matches)."""
    tokens = _tokens(_prep(text))
    return _match_person({_canon(t) for t in tokens if t.isalpha()}, {t for t in tokens if _phone_digits(t)}, records)[0]


def _name_from_command(text: str) -> str:
    """The name in a command such as 'naya customer Bilal Ahmed add karo 0312...' -> 'Bilal Ahmed'."""
    raw = _TOKEN.findall(_prep(text))
    lower = [w.lower() for w in raw]
    in_numbers = {i for _, s, e in _number_runs(lower) for i in range(s, e + 1)}
    keep = [w for i, (w, lw) in enumerate(zip(raw, lower))
            if lw.isalpha() and i not in in_numbers and lw not in _FILLER_WORDS and lw not in _UNIT_OF
            and lw not in _MONEY and lw not in _MULTIPLIERS]
    return " ".join(keep).strip()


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
        self.products: List[Dict[str, Any]] = []
        self.customers: List[Dict[str, Any]] = []
        self.employees: List[Dict[str, Any]] = []
        self.inactive_employees: List[Dict[str, Any]] = []
        self.customer: Optional[Dict[str, Any]] = None
        self.customer_options: List[Dict[str, Any]] = []

    def says(self, vocab: Set[str]) -> bool:
        return bool(self.words & vocab) or any(t in vocab for t in self.tokens if not t.isalpha())

    def _people_words(self) -> Set[str]:
        out: Set[str] = set()
        for r in self.customers + self.employees + self.inactive_employees:
            out.update(_name_tokens(r.get("name") or ""))
        return out

    def unknown_name(self) -> Optional[str]:
        """A word that sounds like a name ('Sajid ka balance', 'Surf ka rate') when nothing matched.
        Never a known customer's or employee's name ('Ali ka 500 udhaar' with no product is not "'Ali' not found")."""
        known = self._people_words()
        for i, t in enumerate(self.tokens[:-1]):
            if (self.tokens[i + 1] in _WORTH and t.isalpha() and t not in _GENERAL and t not in _NUMBER_WORDS
                    and t not in _UNIT_OF and t not in _MONEY and t not in _FILLER_WORDS and _canon(t) not in known):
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
    if not c:
        return _result(intent, "❓ کسٹمر کا نام بولیں جسے فون کرنا ہے۔ (مثال: 'Ali ko phone karo')")
    phone = str(c.get("phone") or "").strip()
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 7:
        return _result(intent, f"⚠️ {c['name']} کا فون نمبر محفوظ نہیں۔ (No phone number saved for {c['name']}.)", {"person": c["name"]})
    url = f"tel:{digits}"
    return _result(intent, f"📞 {c['name']} ({phone}) کو کال ملانے کے لیے نیچے ٹیپ کریں۔",
                   {"person": c["name"], "phone": phone, "phone_url": url}, phone_url=url)


async def _run_report(cmd: _Cmd) -> Dict[str, Any]:
    intent = "run_report"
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
    category = next((name for name, vocab in _EXPENSE_CATEGORIES if cmd.words & vocab), "misc")
    amount = cmd.amount
    entities = {"amount": amount, "category": category, "payment_method": cmd.wallet}
    if amount <= 0:
        return _result(intent, "براہ کرم خرچ کی رقم بتائیں۔ (How much was the expense?)", entities, follow_up_prompt="ASK_AMOUNT")
    if amount > MAX_VOICE_AMOUNT:
        return _too_large(intent, amount, entities)
    override, warning = await _wallet_warning(cmd.wallet, amount)
    confirm = f"{_rs(amount)} کا خرچ '{category.upper()}' میں ریکارڈ کریں؟{warning}"
    plan = {"category": category, "amount": amount, "wallet": cmd.wallet, "override": override}

    async def write():
        from app.services.cashbook_service import create_expense
        await create_expense(ExpenseCreate(category=category, amount=amount, payment_method=cmd.wallet,
                                           note=f"Voice AI: {cmd.text}", override=override, client_id=cmd.client_id),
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
    if cmd.says(_RETURN_WORDS):
        return _result(intent, "↩️ واپسی یا ریفنڈ آواز سے درج نہیں ہوتا۔ آرڈر کی سکرین سے Return کریں۔ "
                               "(Returns and refunds are recorded from the order screen.)", entities)
    if cmd.words & _TO_WORDS and not _from_person(cmd.tokens):
        return _paid_out(intent, cmd, name if c else (cmd.named_buyer() or name), amount, entities)
    if cmd.words & {"udhaar", "udhar", "ادھار"}:
        return _result(intent, "⚠️ یہ ادھار لگتا ہے، وصولی نہیں۔ ادھار سیل کے لیے پروڈکٹ اور مقدار بولیں۔ "
                               "(This sounds like credit, not a payment received.)", entities)
    if cmd.customer_options:
        return _ask_which(intent, cmd.customer_options, entities)
    if not c:
        entities["customer_found"] = False
        return _result(intent, (f"⚠️ سسٹم میں اس نام کا کوئی کسٹمر نہیں ملا۔ Rs. {amount:.0f} کی وصولی درج کرنے کے لیے "
                                "پہلے نیا کسٹمر شامل کریں یا صحیح رجسٹرڈ نام بولیں۔"), entities)
    if amount <= 0:
        return _result(intent, f"{name} نے کتنے پیسے دیے؟ (How much did {name} pay?)", entities, follow_up_prompt="ASK_AMOUNT")
    if amount > MAX_VOICE_AMOUNT:
        return _too_large(intent, amount, entities)
    confirm = (f"{name} سے {_rs(amount)} کی ادائیگی ({cmd.wallet.upper()}) ریکارڈ کریں؟"
               + _after_payment(name, float(c.get("balance_due", 0) or 0), amount))
    plan = {"customer_id": c["id"], "amount": amount, "wallet": cmd.wallet}

    async def write():
        res = await record_customer_payment(CustomerPayment(customer_id=c["id"], amount=amount, payment_method=cmd.wallet,
                                                            note=f"Voice AI: {cmd.text}", client_id=cmd.client_id))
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
    unknown = cmd.unknown_name()
    if unknown:
        return _result(intent, f"⚠️ '{unknown}' نام کا کوئی کسٹمر نہیں ملا۔ (No customer called '{unknown}'.)",
                       {"person": unknown, "customer_found": False})
    # A negative balance is an advance the shop owes back (UC-04), not negative
    # udhaar, so it is reported separately (same rule as the dashboard).
    total = sum(max(0.0, float(c.get("balance_due", 0.0) or 0)) for c in cmd.customers)
    advance = sum(max(0.0, -float(c.get("balance_due", 0.0) or 0)) for c in cmd.customers)
    reply = f"تمام کسٹمرز کا مجموعی بقایہ Rs. {total:.0f} ہے۔"
    if advance > 0:
        reply += f" (ایڈوانس جمع: Rs. {advance:.0f})"
    return _result(intent, reply, {"total_pending": total, "total_advance": advance})


async def _add_customer(cmd: _Cmd) -> Dict[str, Any]:
    intent = "add_customer"
    from app.models.schemas import CustomerCreate
    from app.services.customer_service import create_customer
    phone = next(iter(sorted(cmd.phones)), "")
    name = _name_from_command(cmd.text)
    entities = {"name": name, "phone": phone}
    if len(name) < 2:
        return _result(intent, "نئے کسٹمر کا نام کیا ہے؟ (What is the customer's name?)", entities, follow_up_prompt="ASK_NAME")
    if any((c.get("name") or "").strip().lower() == name.lower() for c in cmd.customers):
        return _result(intent, f"⚠️ '{name}' نام کا کسٹمر پہلے سے موجود ہے۔ (A customer called '{name}' already exists.)", entities)
    label = phone or "نمبر نہیں"
    confirm = f"نیا کسٹمر '{name}' (فون: {label}) شامل کریں؟"
    plan = {"name": name, "phone": phone}

    async def write():
        new = await create_customer(CustomerCreate(name=name, phone=phone, address="", type="regular", opening_balance=0.0))
        return (f"✅ نیا کسٹمر '{name}' (فون: {label}) کامیابی سے شامل ہو گیا۔",
                {"customer_id": new["id"], "name": name, "phone": phone})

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
    li = _line_items(cmd.tokens, cmd.products)
    if li.ambiguous:
        return _ask_which(intent, li.ambiguous[0], prompt=None)
    if li.problems:
        return _result(intent, li.problems[0])
    if not li.lines:
        return _result(intent, "❓ براہ کرم پروڈکٹ کا نام اور مقدار بتائیں تاکہ اسٹاک میں اضافہ ہو سکے۔")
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
    name = emp["name"]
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
        _, nxt, _ = _next_after(tokens, e)
        if nxt in _PERCENT:
            return round(subtotal * value / 100, 2)
        if nxt in _DISCOUNT_WORDS:
            return float(value)
    return 0.0


def _stated_price(tokens: List[str]) -> float:
    """'2 kilo cheeni 250 rupay mein' / 'cheeni ki bori 6500 ki': the price the customer is charged (0 when none is said).

    Only called when the quantity came from a unit, so 'N ki' here is the price, not a Rs.-worth line."""
    for value, money, _, e in _amount_candidates(tokens):
        _, nxt, _ = _next_after(tokens, e)
        if money or nxt in _IN_WORDS or nxt in _WORTH:
            return value
    return 0.0


def _is_arrival(tokens: List[str]) -> bool:
    return bool(set(tokens) & _ARRIVAL) or any(
        a in ("aa", "آ") and b in ("gayi", "gaya", "gaye", "گئی", "گیا", "گئے") for a, b in zip(tokens, tokens[1:]))


def _gives_money(cmd: _Cmd) -> bool:
    """'Ali ko 750 cash se do': an amount given to a person, with no product or goods said."""
    if not cmd.words & _TO_WORDS or cmd.amount <= 0 or cmd.words & _GOODS_WORDS:
        return False
    if not (cmd.customer or cmd.named_buyer()):
        return False
    money_said = any(money for _, money, _, _ in _amount_candidates(cmd.tokens)) or bool(cmd.words & _WALLET_WORDS)
    return money_said or cmd.amount >= 50


async def _create_order(cmd: _Cmd) -> Dict[str, Any]:
    intent = "create_order"
    is_credit = cmd.says(_CREDIT_WORDS)
    method = "credit" if is_credit else cmd.wallet
    if cmd.says(_RETURN_WORDS):
        return _result(intent, "↩️ واپسی آواز سے درج نہیں ہوتی۔ آرڈر کی سکرین سے Return کریں۔ "
                               "(Returns are recorded from the order screen.)")
    if _is_arrival(cmd.tokens):
        return _result(intent, "📦 یہ مال آنے کی بات لگتی ہے، فروخت نہیں۔ اسٹاک کے لیے بولیں: '50 kilo cheeni stock add karo'۔ "
                               "(This sounds like stock arriving, not a sale. Say '50 kilo cheeni stock add karo'.)")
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
    stated = 0.0 if (li.worth_used or len(li.lines) != 1) else _stated_price(cmd.tokens)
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
    if (is_credit and c and cmd.role != "owner" and float(c.get("credit_limit") or 0) > 0
            and float(c.get("balance_due", 0) or 0) + total > float(c["credit_limit"])):
        return _result(intent, f"⚠️ {c['name']} کی ادھار حد (Rs. {float(c['credit_limit']):.0f}) سے زیادہ ہو جائے گا، صرف مالک منظور کر سکتا ہے۔ "
                               f"(This goes over {c['name']}'s credit limit; only the owner can allow it.)")
    cust_name = c["name"] if c else "Walk-in Customer"
    if buyer:
        note += (f" ('{buyer}' نام کا کسٹمر نہیں ملا، یہ واک اِن فروخت ہو گی۔)"
                 f" ('{buyer}' is not a customer; this is recorded as a walk-in sale.)")
    entities = {"items": items, "customer": cust_name, "payment_method": method, "estimated_total": total, "discount": discount}
    disc_text = f" (رعایت: {_rs(discount)})" if discount >= 0.5 else ""
    if is_credit:
        confirm = f"{cust_name} کے کھاتے ({method.upper()}) میں {', '.join(items)} ({_rs(total)}{disc_text}) ادھار درج کریں؟{note}"
    else:
        confirm = f"{cust_name} ({method.upper()}) کے لیے {', '.join(items)} ({_rs(total)}{disc_text}) فروخت ریکارڈ کریں؟{note}"
    plan = {"customer_id": c["id"] if c else None, "method": method, "discount": discount, "total": total,
            "lines": [[_pid(p), q] for p, q, _ in li.lines]}

    async def write():
        order = await create_order(OrderCreate(
            line_items=[OrderLineItem(product_id=_pid(p), quantity=q) for p, q, _ in li.lines],
            discount=discount, payment_method=method, amount_paid_now=0.0 if is_credit else total,
            customer_id=c["id"] if c else None, client_id=cmd.client_id,
        ), created_by=cmd.user.get("_id"), allow_over_limit=cmd.role == "owner")
        saved = float(order.get("total_amount", total) or 0)
        khata = f" ({c['name']} کے کھاتے میں درج)" if c and is_credit else ""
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
}


def _blocked(tokens: List[str]) -> Optional[str]:
    """Why a money or stock command must not be recorded: a 'not', a question or a promise."""
    words = set(tokens)
    if words & _NEGATION:
        return "not"
    if words & _QUESTION or (tokens and tokens[0] == "کیا"):
        return "question"
    pairs = set(zip(tokens, tokens[1:]))
    if words & _FUTURE or any((a in ("dena", "deni", "dene", "دینا", "دینی", "دینے") and b in ("hai", "hain", "he", "ہے", "ہیں"))
                              or (a in ("dene", "دینے") and b in ("wala", "wali", "wale", "والا", "والی", "والے"))
                              for a, b in pairs):
        return "future"
    return None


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
    cmd = _Cmd(raw_text, user, execute, action_id, expected_plan)

    predicted, confidence = predict_intent(_expand_digit_multipliers(raw_text))
    low_confidence = confidence < CONFIDENCE_THRESHOLD
    if low_confidence:
        predicted = "unknown"

    cmd.products = await get_products()
    cmd.customers = await get_customers()
    staff = await get_employees()
    cmd.employees = [e for e in staff if e.get("active", True)]
    cmd.inactive_employees = [e for e in staff if not e.get("active", True)]
    cmd.customer, cmd.customer_options = _match_person(cmd.name_words, cmd.phones, cmd.customers)

    # "Ali ka khata batao" / "Ali ka record do": a named customer's khata (read-only).
    if (predicted in ("unknown", "check_balance") and (cmd.customer or cmd.customer_options)
            and (cmd.words & _KHATA_WORDS or any(ph in raw_text.lower() for ph in _STATEMENT_PHRASES))
            and not _line_items(cmd.tokens, cmd.products).lines):
        predicted, low_confidence = "check_balance", False

    # "علی کو 500 کیش سے دیے" when the model is unsure: money given to a customer gets its answer (it is
    # never saved) instead of "say again". Only without "ne"/"se", so the handler can only explain.
    if (predicted == "unknown" and cmd.words & (_GAVE_WORDS | _GIVE_WORDS) and not _from_person(cmd.tokens)
            and _gives_money(cmd)):
        predicted, low_confidence = "record_payment", False

    # "15000 ka kharcha salary mein likho": a salary, which goes through payroll (UC-07, Table 4.16). As a
    # plain expense, payroll would pay it again at the end of the month.
    if predicted == "add_expense" and cmd.words & _SALARY_WORDS:
        predicted = "pay_salary"

    intent = predicted if predicted in _HANDLERS else "unknown"
    if execute and expected_intent and intent != expected_intent:
        raise VoiceActionChanged()
    if cmd.role == "employee" and intent not in EMPLOYEE_INTENTS:
        result = _refused(intent, raw_text)
    elif intent == "unknown":
        result = _result("unknown", _UNSURE_REPLY if low_confidence else _HELP_REPLY, {"raw_text": raw_text})
    else:
        reason = _blocked(cmd.tokens) if intent in _BLOCKABLE else None
        if reason and execute:
            raise VoiceActionChanged()
        cmd.execute = execute and not reason
        result = await _HANDLERS[intent](cmd)
        if reason:
            result.update(reply=_BLOCK_REPLIES[reason], needs_confirmation=False, confirm_message=None,
                          plan=None, follow_up_prompt=None)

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
