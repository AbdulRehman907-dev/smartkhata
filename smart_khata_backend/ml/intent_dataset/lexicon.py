"""Slot vocabularies for the Smart Khata voice-command dataset.

Every entry has a normalised `value` (what the backend needs) and surface forms
by script:  ur = Urdu (Nastaliq) script,  rom = Roman Urdu / Punjabi,  en = English.
Alternative spellings mimic how Whisper and shopkeepers actually write words
("chawal" / "chaawal" / "chawul").
"""

PRODUCTS = [
    {"value": "rice", "ur": ["چاول", "چاولوں"], "rom": ["chawal", "chaawal", "chawul", "chaval"], "en": ["rice", "basmati rice"]},
    {"value": "sugar", "ur": ["چینی", "شکر"], "rom": ["cheeni", "chini", "shakkar"], "en": ["sugar"]},
    {"value": "flour", "ur": ["آٹا", "آٹے"], "rom": ["aata", "atta", "aate"], "en": ["flour", "atta"]},
    {"value": "ghee", "ur": ["گھی"], "rom": ["ghee", "ghi", "banaspati"], "en": ["ghee", "cooking fat"]},
    {"value": "cooking_oil", "ur": ["تیل", "کوکنگ آئل"], "rom": ["tel", "teil", "cooking oil", "oil"], "en": ["cooking oil", "oil"]},
    {"value": "lentils", "ur": ["دال", "دال چنا", "مسور کی دال"], "rom": ["daal", "dal", "daal chana", "masoor daal"], "en": ["lentils", "daal"]},
    {"value": "tea", "ur": ["چائے کی پتی", "پتی"], "rom": ["chai patti", "patti", "chaye ki patti"], "en": ["tea", "tea leaves"]},
    {"value": "milk", "ur": ["دودھ"], "rom": ["doodh", "dudh"], "en": ["milk"]},
    {"value": "salt", "ur": ["نمک"], "rom": ["namak", "nimak"], "en": ["salt"]},
    {"value": "eggs", "ur": ["انڈے", "انڈا"], "rom": ["anday", "ande", "anda"], "en": ["eggs", "egg"]},
    {"value": "soap", "ur": ["صابن"], "rom": ["sabun", "saban"], "en": ["soap"]},
    {"value": "biscuits", "ur": ["بسکٹ"], "rom": ["biscuit", "biskut"], "en": ["biscuits", "biscuit"]},
    {"value": "gram_flour", "ur": ["بیسن"], "rom": ["besan", "baisan"], "en": ["gram flour", "besan"]},
    {"value": "chilli", "ur": ["لال مرچ", "مرچ"], "rom": ["lal mirch", "mirch", "mirchi"], "en": ["red chilli", "chilli"]},
    {"value": "turmeric", "ur": ["ہلدی"], "rom": ["haldi"], "en": ["turmeric"]},
    {"value": "detergent", "ur": ["سرف", "واشنگ پاؤڈر"], "rom": ["surf", "washing powder"], "en": ["detergent", "washing powder"]},
]

# Quantities: value is the number in the product's unit
QUANTITIES = [
    {"value": 1, "ur": ["ایک", "1"], "rom": ["ek", "aik", "1"], "en": ["one", "1"]},
    {"value": 2, "ur": ["دو", "2"], "rom": ["do", "2"], "en": ["two", "2"]},
    {"value": 3, "ur": ["تین", "3"], "rom": ["teen", "3"], "en": ["three", "3"]},
    {"value": 4, "ur": ["چار", "4"], "rom": ["char", "chaar", "4"], "en": ["four", "4"]},
    {"value": 5, "ur": ["پانچ", "5"], "rom": ["paanch", "panj", "5"], "en": ["five", "5"]},
    {"value": 10, "ur": ["دس", "10"], "rom": ["das", "10"], "en": ["ten", "10"]},
    {"value": 12, "ur": ["بارہ", "12"], "rom": ["baara", "12"], "en": ["twelve", "12"]},
    {"value": 20, "ur": ["بیس", "20"], "rom": ["bees", "20"], "en": ["twenty", "20"]},
    {"value": 25, "ur": ["پچیس", "25"], "rom": ["pachees", "25"], "en": ["25"]},
    {"value": 50, "ur": ["پچاس", "50"], "rom": ["pachaas", "pachas", "50"], "en": ["fifty", "50"]},
    {"value": 0.5, "ur": ["آدھا", "آدھی"], "rom": ["aadha", "adha", "aadhi"], "en": ["half"]},
    {"value": 0.25, "ur": ["پاؤ", "ایک پاؤ"], "rom": ["pao", "paao", "aik pao"], "en": ["quarter"]},
    {"value": 1.5, "ur": ["ڈیڑھ"], "rom": ["dedh", "derh"], "en": ["one and a half"]},
    {"value": 2.5, "ur": ["ڈھائی"], "rom": ["dhai", "dhaai"], "en": ["two and a half"]},
    {"value": 7, "ur": ["سات", "7"], "rom": ["saat", "7"], "en": ["seven", "7"]},
    {"value": 100, "ur": ["سو", "100"], "rom": ["sau", "100"], "en": ["hundred", "100"]},
]

UNITS = [
    {"value": "kg", "ur": ["کلو", "کیلو"], "rom": ["kilo", "kg", "killo"], "en": ["kg", "kilo", "kilograms"]},
    {"value": "litre", "ur": ["لیٹر"], "rom": ["litre", "liter", "letar"], "en": ["litre", "litres"]},
    {"value": "packet", "ur": ["پیکٹ", "پیکٹس"], "rom": ["packet", "pakit", "packet wala"], "en": ["packet", "packets"]},
    {"value": "dozen", "ur": ["درجن"], "rom": ["darjan", "dozen"], "en": ["dozen"]},
    {"value": "bag", "ur": ["بوری", "تھیلا"], "rom": ["bori", "thaila"], "en": ["bag", "sack"]},
    {"value": "piece", "ur": ["عدد", "دانے"], "rom": ["adad", "daane", "piece"], "en": ["piece", "pieces"]},
]

AMOUNTS = [
    {"value": 100, "ur": ["100", "سو"], "rom": ["100", "sau"], "en": ["100", "a hundred"]},
    {"value": 250, "ur": ["250", "ڈھائی سو"], "rom": ["250", "dhai sau"], "en": ["250"]},
    {"value": 300, "ur": ["300", "تین سو"], "rom": ["300", "teen sau"], "en": ["300", "three hundred"]},
    {"value": 500, "ur": ["500", "پانچ سو"], "rom": ["500", "paanch sau", "panj sau"], "en": ["500", "five hundred"]},
    {"value": 750, "ur": ["750", "ساڑھے سات سو"], "rom": ["750", "saarhe saat sau"], "en": ["750"]},
    {"value": 1000, "ur": ["1000", "ایک ہزار", "ہزار"], "rom": ["1000", "ek hazar", "hazaar"], "en": ["1000", "one thousand"]},
    {"value": 1500, "ur": ["1500", "پندرہ سو"], "rom": ["1500", "pandra sau", "dedh hazar"], "en": ["1500", "fifteen hundred"]},
    {"value": 2000, "ur": ["2000", "دو ہزار"], "rom": ["2000", "do hazar", "do hazaar"], "en": ["2000", "two thousand"]},
    {"value": 2500, "ur": ["2500", "ڈھائی ہزار"], "rom": ["2500", "dhai hazar"], "en": ["2500"]},
    {"value": 3200, "ur": ["3200"], "rom": ["3200", "battees sau"], "en": ["3200"]},
    {"value": 5000, "ur": ["5000", "پانچ ہزار"], "rom": ["5000", "paanch hazar"], "en": ["5000", "five thousand"]},
    {"value": 8000, "ur": ["8000", "آٹھ ہزار"], "rom": ["8000", "aath hazar"], "en": ["8000"]},
    {"value": 12000, "ur": ["12000", "بارہ ہزار"], "rom": ["12000", "baara hazar"], "en": ["12000"]},
    {"value": 15000, "ur": ["15000", "پندرہ ہزار"], "rom": ["15000", "pandra hazar"], "en": ["15000", "fifteen thousand"]},
    {"value": 25000, "ur": ["25000", "پچیس ہزار"], "rom": ["25000", "pachees hazar"], "en": ["25000"]},
]

UNIT_COSTS = [
    {"value": 90, "ur": ["90", "نوے"], "rom": ["90", "nabbe"], "en": ["90"]},
    {"value": 120, "ur": ["120", "ایک سو بیس"], "rom": ["120", "ek sau bees"], "en": ["120"]},
    {"value": 150, "ur": ["150", "ڈیڑھ سو"], "rom": ["150", "dedh sau"], "en": ["150"]},
    {"value": 280, "ur": ["280"], "rom": ["280"], "en": ["280"]},
    {"value": 450, "ur": ["450", "ساڑھے چار سو"], "rom": ["450", "saarhe chaar sau"], "en": ["450"]},
]

CUSTOMERS = [
    {"value": "Ali", "ur": ["علی"], "rom": ["Ali"], "en": ["Ali"]},
    {"value": "Muhammad Ali", "ur": ["محمد علی"], "rom": ["Muhammad Ali", "Mohammad Ali"], "en": ["Muhammad Ali"]},
    {"value": "Ahmed", "ur": ["احمد"], "rom": ["Ahmed", "Ahmad"], "en": ["Ahmed"]},
    {"value": "Usman", "ur": ["عثمان"], "rom": ["Usman", "Usmaan"], "en": ["Usman"]},
    {"value": "Tariq", "ur": ["طارق"], "rom": ["Tariq", "Tarik"], "en": ["Tariq"]},
    {"value": "Aslam", "ur": ["اسلم", "چودھری اسلم"], "rom": ["Aslam", "Chaudhry Aslam"], "en": ["Aslam"]},
    {"value": "Imran", "ur": ["عمران"], "rom": ["Imran"], "en": ["Imran"]},
    {"value": "Nadeem", "ur": ["ندیم"], "rom": ["Nadeem"], "en": ["Nadeem"]},
    {"value": "Hamza", "ur": ["حمزہ"], "rom": ["Hamza"], "en": ["Hamza"]},
    {"value": "Shahid", "ur": ["شاہد"], "rom": ["Shahid"], "en": ["Shahid"]},
    {"value": "Fatima", "ur": ["فاطمہ"], "rom": ["Fatima"], "en": ["Fatima"]},
    {"value": "Ayesha", "ur": ["عائشہ"], "rom": ["Ayesha", "Aisha"], "en": ["Ayesha"]},
    {"value": "Rashid", "ur": ["راشد", "راشد صاحب"], "rom": ["Rashid", "Rashid sahab"], "en": ["Rashid"]},
    {"value": "Haji Iqbal", "ur": ["حاجی اقبال"], "rom": ["Haji Iqbal"], "en": ["Haji Iqbal"]},
]

EMPLOYEES = [
    {"value": "Bilal", "ur": ["بلال"], "rom": ["Bilal"], "en": ["Bilal"]},
    {"value": "Kamran", "ur": ["کامران"], "rom": ["Kamran"], "en": ["Kamran"]},
    {"value": "Zahid", "ur": ["زاہد"], "rom": ["Zahid"], "en": ["Zahid"]},
    {"value": "Asif", "ur": ["آصف"], "rom": ["Asif"], "en": ["Asif"]},
    {"value": "Sajid", "ur": ["ساجد"], "rom": ["Sajid"], "en": ["Sajid"]},
    {"value": "Rizwan", "ur": ["رضوان"], "rom": ["Rizwan"], "en": ["Rizwan"]},
    {"value": "Waqas", "ur": ["وقاص"], "rom": ["Waqas"], "en": ["Waqas"]},
    {"value": "Naveed", "ur": ["نوید"], "rom": ["Naveed"], "en": ["Naveed"]},
]

SUPPLIERS = [
    {"value": "Farooq Traders", "ur": ["فاروق ٹریڈرز"], "rom": ["Farooq Traders", "Farooq bhai"], "en": ["Farooq Traders"]},
    {"value": "Madina Wholesale", "ur": ["مدینہ ہول سیل"], "rom": ["Madina Wholesale"], "en": ["Madina Wholesale"]},
    {"value": "Haji Store", "ur": ["حاجی سٹور"], "rom": ["Haji Store", "Haji sahab"], "en": ["Haji Store"]},
    {"value": "Al-Rehman Distributors", "ur": ["الرحمان ڈسٹری بیوٹرز"], "rom": ["Al Rehman Distributors"], "en": ["Al-Rehman Distributors"]},
]

WALLETS = [
    {"value": "cash", "ur": ["کیش", "نقد"], "rom": ["cash", "naqad", "nakad"], "en": ["cash"]},
    {"value": "jazzcash", "ur": ["جاز کیش"], "rom": ["JazzCash", "jazz cash", "jaz cash"], "en": ["JazzCash"]},
    {"value": "easypaisa", "ur": ["ایزی پیسہ"], "rom": ["EasyPaisa", "easy paisa", "easypesa"], "en": ["EasyPaisa"]},
    {"value": "bank", "ur": ["بینک", "بینک ٹرانسفر"], "rom": ["bank", "bank transfer"], "en": ["bank", "bank transfer"]},
]

CATEGORIES = [
    {"value": "utilities", "ur": ["بجلی کا بل", "گیس کا بل", "بجلی"], "rom": ["bijli ka bill", "bijli", "gas ka bill", "light ka bill"], "en": ["electricity bill", "gas bill"]},
    {"value": "rent", "ur": ["کرایہ", "دکان کا کرایہ"], "rom": ["kiraya", "dukaan ka kiraya", "kiraaya"], "en": ["rent", "shop rent"]},
    {"value": "operations", "ur": ["چائے کا خرچہ", "پٹرول", "صفائی"], "rom": ["chai ka kharcha", "petrol", "safai", "chai pani"], "en": ["tea expense", "petrol", "cleaning"]},
    {"value": "other", "ur": ["مرمت", "متفرق خرچہ"], "rom": ["marammat", "mutafarriq kharcha", "repair"], "en": ["repair", "miscellaneous"]},
]

STATUSES = [
    {"value": "present", "ur": ["حاضر", "آیا ہے"], "rom": ["present", "hazir", "aaya hai"], "en": ["present"]},
    {"value": "absent", "ur": ["غیر حاضر", "نہیں آیا"], "rom": ["absent", "ghair hazir", "nahi aaya"], "en": ["absent"]},
    {"value": "half_day", "ur": ["آدھا دن", "ہاف ڈے"], "rom": ["half day", "aadha din"], "en": ["half day"]},
    {"value": "leave", "ur": ["چھٹی پر", "چھٹی"], "rom": ["chutti pe", "chutti", "leave pe"], "en": ["on leave"]},
]

PERIODS = [
    {"value": "today", "ur": ["آج", "آج کی"], "rom": ["aaj", "aaj ki"], "en": ["today", "today's"]},
    {"value": "yesterday", "ur": ["کل", "گزشتہ کل"], "rom": ["kal", "kal ki"], "en": ["yesterday", "yesterday's"]},
    {"value": "week", "ur": ["اس ہفتے", "ہفتے"], "rom": ["is hafte", "hafte", "is week"], "en": ["this week", "weekly"]},
    {"value": "month", "ur": ["اس مہینے", "مہینے"], "rom": ["is mahine", "mahine", "is month"], "en": ["this month", "monthly"]},
    {"value": "last_month", "ur": ["پچھلے مہینے"], "rom": ["pichle mahine", "pichhle mahine"], "en": ["last month"]},
]

PAYMENT_TYPES = [
    {"value": "credit", "ur": ["ادھار", "کھاتے میں"], "rom": ["udhaar", "udhar", "khate mein", "credit pe"], "en": ["on credit", "credit"]},
    {"value": "cash", "ur": ["نقد", "کیش"], "rom": ["cash", "naqad"], "en": ["cash", "in cash"]},
]

SLOTS = {
    "product": ("PRODUCT", PRODUCTS),
    "product2": ("PRODUCT", PRODUCTS),
    "qty": ("QUANTITY", QUANTITIES),
    "qty2": ("QUANTITY", QUANTITIES),
    "unit": ("UNIT", UNITS),
    "unit2": ("UNIT", UNITS),
    "amount": ("AMOUNT", AMOUNTS),
    "unit_cost": ("UNIT_COST", UNIT_COSTS),
    "customer": ("CUSTOMER", CUSTOMERS),
    "employee": ("EMPLOYEE", EMPLOYEES),
    "supplier": ("SUPPLIER", SUPPLIERS),
    "wallet": ("WALLET", WALLETS),
    "category": ("CATEGORY", CATEGORIES),
    "status": ("STATUS", STATUSES),
    "period": ("PERIOD", PERIODS),
    "payment_type": ("PAYMENT_TYPE", PAYMENT_TYPES),
}

ENTITY_LABELS = sorted({label for label, _ in SLOTS.values()})

PHONES = [
    {"value": "03001234567", "ur": ["03001234567"], "rom": ["03001234567", "0300 1234567"], "en": ["03001234567"]},
    {"value": "03214567890", "ur": ["03214567890"], "rom": ["03214567890", "0321 4567890"], "en": ["03214567890"]},
    {"value": "03331122334", "ur": ["03331122334"], "rom": ["03331122334"], "en": ["03331122334"]},
    {"value": "03459876543", "ur": ["03459876543"], "rom": ["03459876543", "0345 9876543"], "en": ["03459876543"]},
    {"value": "03117654321", "ur": ["03117654321"], "rom": ["03117654321"], "en": ["03117654321"]},
]

SLOTS.update({
    "amount2": ("AMOUNT", AMOUNTS),
    "phone": ("PHONE", PHONES),
    "new_customer": ("CUSTOMER", CUSTOMERS),
    "price": ("AMOUNT", UNIT_COSTS + AMOUNTS[:4]),
})
ENTITY_LABELS = sorted({label for label, _ in SLOTS.values()})
