"""Per-shop spelling matcher for spoken product words (22 Dec 2026).

The phone's speech recogniser writes the same word many ways ("chawal", "chawl", "chaawl", "chaval"), Punjabi and
Urdu speakers say it differently, and every shop has its own products. Exact word lists cannot cover that, so each
shop gets a small character n-gram model of its own product vocabulary: the words of each product's English and
Urdu name, the other names the shop gave it (aliases), and the everyday names of its kind (chawal, chol, cheeni,
khand, ...).

Each word is first evened out (double letters, aa/ee/oo, w/v, au/ou, Urdu letter forms and vowel marks), then cut
into 2- and 3-letter pieces with start and end marks. Pieces are weighted by TF-IDF over the shop's vocabulary, so a
piece every product shares counts little, and a spoken word is compared with every vocabulary word by cosine
similarity. Above ACCEPT the word is read as that vocabulary word; between SUGGEST and ACCEPT the shopkeeper is asked
"did you mean ...?" with the products it could be. The model is rebuilt whenever the shop's products change (it takes
milliseconds), and words the voice system already knows (numbers, units, verbs, customer and staff names) are never
changed.
"""
import math
import re
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

ACCEPT = 0.55  # chosen on the dev set (22 Dec 2026): no wrong product there at 0.50 to 0.75
SUGGEST = 0.35
USE_MATCHER = True  # switched off only to measure what it adds

_URDU_FORMS = str.maketrans({"ے": "ی", "ۓ": "ی", "ي": "ی", "ى": "ی", "ك": "ک", "ۃ": "ہ", "ة": "ہ", "ں": "ن",
                             "ؤ": "و", "أ": "ا", "آ": "ا", "إ": "ا", "ئ": "ی", "ݨ": "ن", "ڑ": "ڑ"})
_MARKS = re.compile("[\u064B-\u065F\u0670\u06EA-\u06ED]")
_DOUBLES = re.compile(r"(.)\1+")
_ROMAN_PAIRS = (("ey", "ay"), ("au", "o"), ("ou", "o"), ("ph", "f"), ("w", "v"), ("q", "k"), ("ee", "i"),
                ("oo", "u"), ("aa", "a"), ("y", "i"))


def normalize(word: str) -> str:
    """One spelling for the many ways a word is written: 'Chaawal' -> 'chaval', 'chaul' -> 'chol', 'ے' -> 'ی'."""
    w = word.lower().strip()
    if not w:
        return w
    if w.isascii():
        for a, b in _ROMAN_PAIRS:
            w = w.replace(a, b)
        return _DOUBLES.sub(r"\1", w)
    w = _MARKS.sub("", w.translate(_URDU_FORMS))
    return _DOUBLES.sub(r"\1", w)


def _grams(word: str) -> Counter:
    w = f"^{normalize(word)}$"
    return Counter(w[i:i + n] for n in (2, 3) for i in range(len(w) - n + 1))


class ShopVocabulary:
    """The words that name this shop's products, as weighted letter pieces."""

    def __init__(self, words: Iterable[str]):
        self.words = sorted({w for w in words if w and len(w) >= 2})
        grams = {w: _grams(w) for w in self.words}
        df: Counter = Counter()
        for g in grams.values():
            df.update(g.keys())
        n = max(1, len(self.words))
        self.idf = {g: math.log((1 + n) / (1 + c)) + 1.0 for g, c in df.items()}
        self.vectors = {w: self._weigh(g) for w, g in grams.items()}

    def _weigh(self, grams: Counter) -> Dict[str, float]:
        vec = {g: c * self.idf.get(g, math.log(1 + max(1, len(self.words))) + 1.0) for g, c in grams.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {g: v / norm for g, v in vec.items()}

    def nearest(self, word: str, k: int = 3) -> List[Tuple[str, float]]:
        """The k vocabulary words most like `word`, best first, with their similarity (0 to 1)."""
        vec = self._weigh(_grams(word))
        scored = []
        for w, v in self.vectors.items():
            if (w.isascii()) != (word.isascii()):  # Roman is compared with Roman, Urdu with Urdu
                continue
            sim = sum(x * v.get(g, 0.0) for g, x in vec.items())
            if normalize(w) == normalize(word):
                sim = 1.0
            scored.append((w, round(sim, 3)))
        scored.sort(key=lambda t: -t[1])
        return scored[:k]


_CACHE: Dict[Any, Tuple[ShopVocabulary, Dict[str, Set[str]]]] = {}


def _vocabulary(products: List[Dict[str, Any]]) -> Tuple[ShopVocabulary, Dict[str, Set[str]]]:
    """The shop's vocabulary, and for each word the products it names (rebuilt when products change)."""
    from app.services import ai_service as ai

    key = tuple(sorted((str(ai._pid(p)), p.get("name") or "", p.get("urdu_name") or "",
                        tuple(p.get("aliases") or ())) for p in products)) + (ai.USE_REGIONAL_NAMES,)
    if key in _CACHE:
        return _CACHE[key]
    owners: Dict[str, Set[str]] = {}
    for p in products:
        pid = str(ai._pid(p))
        own: Set[str] = set()
        for name in [p.get("name") or "", p.get("urdu_name") or ""] + [a for a in (p.get("aliases") or []) if isinstance(a, str)]:
            own.update(ai._sig_words(name))
        kinds = set()
        for keys, aliases in ai._product_groups():
            if keys & own:
                kinds |= aliases
        for roman, urdu in ai._PRODUCT_WORDS.items():
            if urdu in own:
                kinds.add(roman)
        for w in own | kinds:
            if w.isalpha():
                owners.setdefault(w, set()).add(pid)
    vocab = ShopVocabulary(owners)
    if len(_CACHE) > 64:
        _CACHE.clear()
    _CACHE[key] = (vocab, owners)
    return vocab, owners


_KNOWN: Optional[Set[str]] = None
# A word after these is a person's name ("naam Ahmed Khan", "customer Tariq"), never a product
# After these the words are an address ("pata Chak 89/6-R", "gali Bilal"): left as said
_ADDRESS_CUES = {"address", "pata", "patta", "پتہ", "پتا", "ایڈریس", "gali", "galli", "گلی", "mohalla", "muhalla", "محلہ",
                 "chak", "چک", "makan", "house", "street", "road", "colony", "block", "sector", "town", "village",
                 "gaon", "pind", "گاؤں", "پنڈ"}
_NAME_CUES = {"naam", "name", "نام", "customer", "gahak", "grahak", "کسٹمر", "گاہک", "mr", "mister", "janab", "جناب"}


def _known_words() -> Set[str]:
    """Every word the voice system already understands (numbers, units, verbs, wallets, ...): never 'corrected'."""
    global _KNOWN
    if _KNOWN is None:
        from app.services import ai_service as ai
        from app.services import cart_voice as cv
        known: Set[str] = set()
        for mod in (ai, cv):
            for name, val in vars(mod).items():
                if not name.startswith("_") or name in ("_PRODUCT_WORDS", "_PRODUCT_WORDS_URDU", "_PRODUCT_GROUPS",
                                                        "_REGIONAL_NAMES"):
                    continue
                if isinstance(val, (set, frozenset)):
                    known |= {v for v in val if isinstance(v, str)}
                elif isinstance(val, dict):
                    known |= {k for k in val if isinstance(k, str)}
                    if name in ("_NAME_SPELLINGS", "_NAME_CANON"):  # people's names ("Khan" is not "khand")
                        known |= {w for v in val.values() if isinstance(v, str) for w in v.split()}
        _KNOWN = {k.lower() for k in known}
    return _KNOWN


def correct_text(text: str, products: List[Dict[str, Any]], people: Iterable[str] = ()) -> Tuple[str, List[Tuple[str, str]], List[Tuple[str, List[str]]]]:
    """Reads misheard or regional product words in `text` as the shop's own words.

    Returns (text with the sure corrections made, [(said, read as)], [(said, [product ids it may mean])])."""
    from app.services import ai_service as ai

    if not USE_MATCHER or not products or not text:
        return text, [], []
    vocab, owners = _vocabulary(products)
    known = _known_words()
    people = {p.lower() for p in people}
    tokens = ai._TOKEN.findall(text)
    fixes: List[Tuple[str, str]] = []
    guesses: List[Tuple[str, List[str]]] = []
    out = []
    for i, raw in enumerate(tokens):
        t = raw.lower()
        if t in _ADDRESS_CUES:
            break  # the rest is an address
        prev = tokens[i - 1].lower() if i else ""
        if (not t.isalpha() or len(t) < 3 or t in known or t in people or t in owners
                or prev in _NAME_CUES or (out and out[-1].lower() in people)
                or ai._match_products([t], products)):
            out.append(raw)
            continue
        best = vocab.nearest(t)
        if best and best[0][1] >= ACCEPT:
            fixes.append((raw, best[0][0]))
            out.append(best[0][0])
            continue
        maybe: List[str] = []
        for w, sim in best:
            if sim >= SUGGEST:
                maybe += [pid for pid in sorted(owners.get(w, ())) if pid not in maybe]
        if maybe:
            guesses.append((raw, maybe[:6]))
        out.append(raw)
    if not fixes:
        return text, fixes, guesses
    # Replace only the misheard words; everything else stays exactly as it was said ("89/6-R" keeps its form)
    fixed = {said.lower(): word for said, word in fixes}
    pattern = re.compile(r"(?<!\w)(" + "|".join(re.escape(w) for w in fixed) + r")(?!\w)", re.IGNORECASE)
    return pattern.sub(lambda m: fixed[m.group(1).lower()], text), fixes, guesses
