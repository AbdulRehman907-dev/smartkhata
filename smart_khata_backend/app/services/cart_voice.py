"""Voice commands for the open cart on the New Sale (POS) screen.

A customer at the counter asks for one item after another ("2 kilo chawal daal do", then "3 kilo cheeni bhi"),
changes one ("cheeni 2 kilo kar do") or takes one off ("chawal hata do"). The cart lives in the app: each command
is read here against the cart the app sends, and the new cart comes back. Nothing is saved and no stock moves
here. When the shopkeeper says the order is done ("bas", "bill bana do") the whole cart is read back once, and
the app saves it as one order through POST /api/orders (offline queue and client_id as for any sale).

Rules only, on top of the sale reader in ai_service: on this screen every command is about the cart, so the
intent model is not asked which of its 19 intents a command is.
"""
from typing import Any, Dict, List, Optional, Set

from app.services import ai_service as ai
from app.services.customer_service import get_customers
from app.services.inventory_service import get_products


def _w(text: str) -> Set[str]:
    return set(text.split())


# Take an item off: Roman Urdu, Urdu, Punjabi (Shahmukhi and Roman) and English.
_REMOVE = _w("hata hatao hataao hatado hatana hatadein hatayen nikal nikalo nikaal nikaalo nikaldo nikaaldo nikalna "
             "remove delete cancel kaat kato kaato kaatdo kadd kaddo kad kadh kaddh kadho kaddho "
             "ہٹا ہٹاؤ ہٹادو ہٹانا ہٹائیں نکال نکالو نکالدو نکالنا کینسل ڈیلیٹ ریموو کاٹ کاٹو کڈھ کڈ کڈو کڈھو")
# Change a line to the quantity said: "cheeni 2 kilo kar do", "make it 3", "sirf 1 kilo".
_CHANGE = _w("change make badal badlo badaldo badli tabdeel sirf only just set update instead jagah replace correct "
             "بدل بدلو بدلدو تبدیل صرف جگہ")
_DO_VERB = _w("kar kardo karo karde kardein karden kardena kr krdo kro کر کردو کرو کردے کریں")
# Add (more of) an item: "daal do", "aur", "bhi", Punjabi "hor" / "pa do".
_ADD = _w("add daal dal daalo dalo daaldo daldo shamil aur bhi more extra plus mazeed zyada ziada ziyada hor "
          "ڈال ڈالو ڈالدو شامل اور بھی مزید زیادہ ہور")
_REDUCE = _w("kam ghata ghatao ghataao ghatado less reduce decrease minus کم گھٹا گھٹاؤ گھٹادو")
_ALL = _w("sab sabhi sara saara sare saare all everything poora pura cart tokri سب سارا سارے پورا کارٹ ٹوکری")
_EMPTY = _w("khali khaali empty clear خالی")
# The order is done: read the cart back for confirmation.
_DONE = _w("bas bus complete checkout done finish finished khatam mukammal bill bil itna itni mukk "
           "بس مکمل ختم بل اتنا اتنی مک")
_DONE_PAIRS = {("ho", "gaya"), ("ho", "gya"), ("ho", "gia"), ("ho", "gea"), ("ہو", "گیا"), ("ہو", "گئی"),
               ("check", "out"), ("thats", "all"), ("s", "all"), ("that", "all"), ("order", "pura"), ("order", "complete"),
               ("bill", "banao"), ("bill", "bana"), ("بل", "بناؤ"), ("بل", "بنا"), ("ho", "gaye"), ("hogaya", ""),
               ("ہوگیا", "")}
_HOW_MUCH = _w("kitna kitne kitni kya how much what کتنا کتنے کتنی کیا")
_WALK_IN = _w("walkin walk-in aam عام")
_WALK_IN_PAIRS = {("walk", "in"), ("one", "time"), ("ek", "dafa"), ("aik", "dafa"), ("ایک", "دفعہ"), ("واک", "ان")}
_NAME = _w("naam name نام")
_NAME_SKIP = ai._FILLER_WORDS | ai._NAME_STOP | _w("hai he ha hain is ہے ہیں customer gahak grahak گاہک کسٹمر walk in "
                                                    "walkin aam عام")
_NAME_SKIP |= ai._CREDIT_WORDS | ai._KHATA_WORDS | ai._WALLET_WORDS | _DONE | ai._WRITE_WORDS
_GIVE = ai._GIVE_WORDS | _w("dena dijiye dein den deyo dyo")


def _rs(x: float) -> str:
    return ai._rs(x)


def _qty(q: float) -> str:
    return ai._fmt_qty(q)


class _Cart:
    """The cart the app sent, with each product looked up in the shop's list."""

    def __init__(self, sent: List[Dict[str, Any]], products: List[Dict[str, Any]]) -> None:
        self.by_id = {ai._pid(p): p for p in products}
        self.qty: Dict[str, float] = {}
        for line in sent:
            pid = str(line.get("product_id") or "")
            q = float(line.get("quantity") or 0)
            if pid in self.by_id and q > 0:
                self.qty[pid] = round(self.qty.get(pid, 0.0) + q, 3)

    def has(self, pid: str) -> bool:
        return pid in self.qty

    def lines(self) -> List[Dict[str, Any]]:
        out = []
        for pid, q in self.qty.items():
            p = self.by_id[pid]
            price = ai._price(p)
            out.append({"product_id": pid, "product_name": p.get("name", ""), "urdu_name": p.get("urdu_name"),
                        "unit": p.get("unit") or "", "unit_price": price, "quantity": q,
                        "line_total": round(q * price, 2), "stock": float(p.get("current_stock", 0) or 0)})
        return out

    def total(self) -> float:
        return round(sum(line["line_total"] for line in self.lines()), 2)

    def summary(self) -> str:
        return ", ".join(f"{_qty(line['quantity'])} {line['unit']} {line['product_name']}" for line in self.lines())


def _pairs(tokens: List[str]) -> Set[tuple]:
    return set(zip(tokens, tokens[1:])) | {(t, "") for t in tokens}


def _says_done(tokens: List[str], words: Set[str]) -> bool:
    return bool(words & _DONE) or bool(_pairs(tokens) & _DONE_PAIRS)


def _walk_in_name(tokens: List[str], raw: List[str]) -> Optional[str]:
    """'naam Ahmed hai', 'customer ka naam Ahmed Raza', 'Ahmed naam hai': the name of a one-time customer."""
    for i, t in enumerate(tokens):
        if t not in _NAME:
            continue
        after: List[str] = []
        for j in range(i + 1, len(tokens)):
            if tokens[j].isalpha() and tokens[j] not in _NAME_SKIP and len(after) < 3:
                after.append(raw[j])
            elif after or not tokens[j].isalpha():  # the name ends at the next ordinary word or a comma
                break
        if after:
            return " ".join(after)
        before: List[str] = []
        j = i - 1
        while j >= 0 and tokens[j].isalpha() and tokens[j] not in _NAME_SKIP and len(before) < 3:
            before.insert(0, raw[j])
            j -= 1
        if before:
            return " ".join(before)
    return None


_CUSTOMER_WORD = _w("customer gahak grahak client کسٹمر گاہک گراہک")
_OWNER_MARK = _w("ke ka ki ko da di de کے کا کی کو دا دی دے")
# After "X ke / ka": the buyer is X ("Tariq ke liye", "Tariq ka order", "Tariq ke khate mein", "Tariq ke naam").
_FOR_WHOM = _w("liye lie liya order khate khata khatay khatey khaate naam hisaab hisab udhaar udhar bill لیے لئے آرڈر "
               "کھاتے کھاتہ کھاتا خاطے خاتے نام حساب ادھار بل")


def _unknown_name(cmd: Any, extra_skip: Set[str]) -> Optional[str]:
    """A buyer's name that is not in the customer list: 'customer Tariq hai', 'Tariq customer hai', 'Tariq ke liye',
    'Tariq ke khate mein', 'Tariq ko 2 kilo cheeni', 'for Tariq'. None when no such name is said."""
    toks, raw = cmd.tokens, cmd.raw_tokens

    def ok(t: str) -> bool:
        return cmd._name_like(t) and t not in extra_skip and t not in _NAME_SKIP

    def run_before(i: int) -> List[str]:
        out: List[str] = []
        j = i - 1
        while j >= 0 and ok(toks[j]) and len(out) < 3:
            out.insert(0, raw[j])
            j -= 1
        return out

    def run_after(i: int) -> List[str]:
        out: List[str] = []
        j = i + 1
        while j < len(toks) and ok(toks[j]) and len(out) < 3:
            out.append(raw[j])
            j += 1
        return out

    for i, t in enumerate(toks):
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        found: List[str] = []
        if t in _CUSTOMER_WORD:
            found = run_after(i) or run_before(i)
        elif t in _OWNER_MARK and (t in ("ko", "کو") or nxt in _FOR_WHOM):
            found = run_before(i)
        elif t == "for":
            found = run_after(i)
        if found:
            return " ".join(found)
    return None


def _without_put_verb(tokens: List[str], products: List[Dict[str, Any]]) -> List[str]:
    """'2 kilo chawal daal do': 'daal' is 'put', not the lentil, when another product is named."""
    out = []
    for i, t in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if t in ("daal", "dal", "ڈال") and nxt in _GIVE:
            rest = tokens[:i] + tokens[i + 1:]
            if ai._match_products([w for w in rest if w.isalpha()], products):
                continue
        out.append(t)
    return out


def _result(action: str, reply: str, cart: _Cart, ok: bool = True, **extra: Any) -> Dict[str, Any]:
    out = {"action": action, "ok": ok, "reply": reply, "cart": cart.lines(), "total": cart.total(),
           "customer": None, "walk_in_name": None, "payment_method": None, "paid_now": None,
           "needs_customer": False, "options": []}
    out.update(extra)
    return out


def _stock_problem(p: Dict[str, Any], qty: float) -> Optional[str]:
    stock = float(p.get("current_stock", 0) or 0)
    if qty > stock + 1e-9:
        unit = p.get("unit") or ""
        return (f"⚠️ {p['name']} کا اسٹاک صرف {stock:g} {unit} ہے۔ "
                f"(Only {stock:g} {unit} of {p['name']} in stock.)")
    return None


async def interpret_cart_command(text: str, cart_lines: List[Dict[str, Any]], customer_id: Optional[str] = None,
                                 user: Optional[Dict[str, Any]] = None,
                                 walk_in_name: Optional[str] = None) -> Dict[str, Any]:
    products = await get_products()
    customers = await get_customers()
    cart = _Cart(cart_lines, products)
    cmd = ai._Cmd(ai._clean_text(text), user, False, None, None)
    cmd.products = products
    cmd.customers = customers
    cmd.name_words = ai._people_words(cmd.tokens, products)
    cmd.customer, cmd.customer_options = ai._match_person(cmd.name_words, cmd.phones, customers)
    toks, words = cmd.tokens, cmd.words
    pairs = _pairs(toks)
    current = next((c for c in customers if c.get("id") == customer_id), None) if customer_id else None

    if not toks:
        return _result("none", "❓ کچھ سنائی نہیں دیا۔ (Nothing was heard.)", cart, ok=False)

    removing = bool(words & _REMOVE) or ("nahi" in words and "chahiye" in words) or (
        "نہیں" in words and "چاہیے" in words) or ({"nai", "نئیں"} & words and {"chahida", "چاہیدا"} & words) or bool(words & {"mat", "مت"})  # "cheeni mat daalo"

    # Empty the whole cart: "sab hata do", "cart khali karo", "clear cart".
    if (removing or words & _EMPTY) and words & _ALL or (words & _EMPTY and ("cart" in words or "کارٹ" in words)):
        if not ai._match_products([t for t in toks if t.isalpha() and t not in _ALL], products):
            cart.qty.clear()
            return _result("clear", "🗑️ کارٹ خالی کر دیا۔ (The cart is empty now.)", cart)

    li = ai._line_items(_without_put_verb(toks, products), products)
    if li.ambiguous:
        names = " / ".join(p.get("name", "") for p in li.ambiguous[0][:6])
        return _result("none", f"❓ کون سا؟ {names} (Which one: {names}?)", cart, ok=False,
                       options=[{"product_id": ai._pid(p), "name": p.get("name")} for p in li.ambiguous[0][:6]])
    done = _says_done(toks, words)
    vocab = _REMOVE | _CHANGE | _DO_VERB | _ADD | _REDUCE | _ALL | _EMPTY | _DONE | _HOW_MUCH | _WALK_IN | _NAME
    stranger = None if cmd.customer or cmd.customer_options else _unknown_name(cmd, vocab)
    said_name = _walk_in_name(toks, cmd.raw_tokens) if not cmd.customer else None
    buyer = said_name or stranger
    not_listed = (f" ('{stranger}' کسٹمر لسٹ میں نہیں، واک اِن کسٹمر۔) ('{stranger}' is not in the customer list: "
                  f"walk-in customer.)") if stranger and not said_name else ""
    reducing = bool(words & _REDUCE)
    changing = bool(words & _CHANGE) or (bool(words & _DO_VERB) and not (words & _ADD) and not done)

    if li.lines and removing:
        said, gone, missing = li.spoken(), [], []
        spoken_ids = {ai._pid(line[0]) for line in said}
        for p, q, _ in li.lines:
            pid = ai._pid(p)
            if not cart.has(pid):
                missing.append(p["name"])
            elif pid in spoken_ids and q < cart.qty[pid] - 1e-9:  # "1 kilo cheeni nikal do" with 3 kilo in the cart
                cart.qty[pid] = round(cart.qty[pid] - q, 3)
                gone.append(f"{_qty(q)} {p.get('unit', '')} {p['name']}")
            else:
                del cart.qty[pid]
                gone.append(p["name"])
        if not gone:
            return _result("remove", f"⚠️ {', '.join(missing)} کارٹ میں نہیں ہے۔ ({', '.join(missing)} is not in the cart.)",
                           cart, ok=False)
        note = f" ({', '.join(missing)} کارٹ میں نہیں تھا۔ / was not in the cart.)" if missing else ""
        return _result("remove", f"➖ {', '.join(gone)} ہٹا دیا۔ کل {_rs(cart.total())}۔ "
                                 f"(Removed {', '.join(gone)}. Total {_rs(cart.total())}.){note}", cart)

    if li.problems:
        return _result("none", li.problems[0], cart, ok=False)

    if li.lines and reducing:
        changed = []
        for p, q, _ in li.lines:
            pid = ai._pid(p)
            if not cart.has(pid):
                return _result("set", f"⚠️ {p['name']} کارٹ میں نہیں ہے۔ ({p['name']} is not in the cart.)", cart, ok=False)
            if pid in li.guessed:
                return _result("set", f"❓ {p['name']} کتنا کم کرنا ہے؟ (How much less {p['name']}?)", cart, ok=False)
            left = round(cart.qty[pid] - q, 3)
            if left <= 1e-9:
                del cart.qty[pid]
                changed.append(f"{p['name']} ہٹا دیا (removed)")
            else:
                cart.qty[pid] = left
                changed.append(f"{p['name']} {_qty(left)} {p.get('unit', '')}")
        return _result("set", f"✏️ {', '.join(changed)}۔ کل {_rs(cart.total())}۔ (Total {_rs(cart.total())}.)", cart)

    if li.lines and changing:
        changed = []
        for p, q, _ in li.lines:
            pid = ai._pid(p)
            if pid in li.guessed:
                return _result("set", f"❓ {p['name']} کتنا کرنا ہے؟ (How much {p['name']} should it be?)", cart, ok=False)
            problem = _stock_problem(p, q)
            if problem:
                return _result("set", problem, cart, ok=False)
            was = cart.qty.get(pid)
            cart.qty[pid] = q
            changed.append(f"{p['name']}: {_qty(was) + ' → ' if was else ''}{_qty(q)} {p.get('unit', '')}")
        return _result("set", f"✏️ {', '.join(changed)}۔ کل {_rs(cart.total())}۔ (Total {_rs(cart.total())}.)", cart)

    added: List[str] = []
    if li.lines:
        if words & ai._QUESTION and not li.spoken() and not done:  # "cheeni kitne ki hai": a question, not an order
            p = li.lines[0][0]
            return _result("none", f"ℹ️ {p['name']}: {_rs(ai._price(p))} فی {p.get('unit', '')}، اسٹاک "
                                   f"{float(p.get('current_stock', 0) or 0):g}۔ ({_rs(ai._price(p))} per {p.get('unit', '')}.)",
                           cart)
        for p, q, _ in li.lines:
            pid = ai._pid(p)
            new_qty = round(cart.qty.get(pid, 0.0) + q, 3)
            problem = _stock_problem(p, new_qty)
            if problem:
                return _result("add", problem, cart, ok=False)
            cart.qty[pid] = new_qty
            # "ek litre tel" for "Cooking Oil (1 Litre)": the size in the name is not a missing quantity
            guessed = " (مقدار نہیں بولی گئی / quantity not said)" if pid in li.guessed and not ai._number_runs(toks) else ""
            added.append(f"{_qty(q)} {p.get('unit', '')} {p['name']}{guessed}")
        if not done:
            return _result("add", f"➕ {', '.join(added)} کارٹ میں ڈال دیا۔ کل {_rs(cart.total())}۔ "
                                  f"(Added {', '.join(added)}. Total {_rs(cart.total())}.){not_listed}", cart,
                           customer=_who(cmd.customer), walk_in_name=buyer, walk_in=bool(buyer))

    # A new customer to add to the list: "naya customer Tariq", "Tariq ko customer bana do". The app opens its
    # Add Customer form filled in; the customer is saved only when that form is saved.
    if not li.lines and ai._says_new_customer(toks, bool(cmd.customer)):
        if cmd.customer:
            return _result("customer", f"👤 {cmd.customer['name']} پہلے سے کسٹمر ہے۔ ({cmd.customer['name']} is already "
                                       f"a customer.)", cart, customer=_who(cmd.customer))
        details = ai._customer_details(text)
        new_name = (details.get("name") or stranger or said_name or walk_in_name or "").strip()
        phone = details.get("phone") or None
        reply = (f"👤 '{new_name}' کو کسٹمر بنانے کا فارم کھل رہا ہے، Add دبائیں۔ (Add '{new_name}' as a customer: "
                 f"check the form and tap Add.)" if new_name else
                 "👤 نئے کسٹمر کا نام فارم میں لکھیں۔ (Type the new customer's name in the form.)")
        return _result("new_customer", reply, cart, walk_in_name=new_name or None,
                       new_customer={"name": new_name, "phone": phone})

    # Who is buying: a customer in the list, or a one-time (walk-in) customer, with or without a name.
    if cmd.customer_options:
        names = " / ".join(c.get("name", "") for c in cmd.customer_options[:6])
        return _result("none", f"❓ کون سا کسٹمر؟ {names} (Which customer: {names}?)", cart, ok=False)
    customer = cmd.customer or current
    walk_in = bool(words & _WALK_IN) or bool(pairs & _WALK_IN_PAIRS)
    name = buyer
    if walk_in or name:
        customer = None

    if done:
        if not name and not customer and walk_in_name:  # named earlier in this sale
            name = " ".join(walk_in_name.split()) or None
        if not cart.qty:
            return _result("checkout", "⚠️ کارٹ خالی ہے، پہلے چیزیں بتائیں۔ (The cart is empty: say the items first.)",
                           cart, ok=False)
        on_khata = cmd.says(ai._CREDIT_WORDS)
        paid, _ = ai._paid_now(toks)
        total = cart.total()
        method = cmd.wallet
        if on_khata:
            method = "partial" if 0 < paid < total else "credit"
        extra = {"customer": _who(customer), "walk_in_name": name, "payment_method": method,
                 "paid_now": paid if method == "partial" else None}
        if method in ("credit", "partial") and not customer:
            who_ur = f"'{name}' کسٹمر لسٹ میں نہیں۔ " if name else ""
            who_en = f"'{name}' is not in your customer list. " if name else ""
            return _result("checkout", f"⚠️ {who_ur}واک اِن (ایک دفعہ کا) کسٹمر پورا بل ابھی ادا کرتا ہے۔ ادھار کے لیے پہلے "
                                       f"کسٹمر لسٹ میں شامل کریں۔ ({who_en}A walk-in customer pays the whole bill now. To put "
                                       f"it on a khata, add them as a customer first.)", cart, ok=False, needs_customer=True,
                           **{k: v for k, v in extra.items() if k != "payment_method"})
        who = customer["name"] if customer else (f"{name} (walk-in)" if name else "Walk-in")
        how = {"credit": "کھاتے میں ادھار (on khata)",
               "partial": f"{_rs(paid)} ابھی، {_rs(total - paid)} کھاتے میں (now / on khata)"}.get(method, method.upper())
        first = f"➕ {', '.join(added)}۔ " if added else ""
        return _result("checkout", f"{first}🧾 {who}: {cart.summary()} — کل {_rs(total)}، {how}۔ درج کریں؟ "
                                   f"(Total {_rs(total)}. Confirm?)", cart, **extra)

    if cmd.customer or walk_in or name:  # a name said here is a walk-in's (a known one was matched above)
        if cmd.customer:
            reply = f"👤 کسٹمر: {cmd.customer['name']} (Customer: {cmd.customer['name']})"
        else:
            reply = (f"👤 واک اِن کسٹمر{': ' + name if name else ''} (Walk-in customer{': ' + name if name else ''}). "
                     f"پورا بل ابھی ادا ہو گا۔ (Pays the whole bill now.)")
            if stranger and not said_name:
                reply = (f"👤 '{stranger}' کسٹمر لسٹ میں نہیں۔ واک اِن کسٹمر، پورا بل ابھی ادا ہو گا۔ ادھار کے لیے بولیں "
                         f"'naya customer {stranger}'۔ ('{stranger}' is not in the customer list: walk-in customer, "
                         f"pays in full. For credit, say 'naya customer {stranger}'.)")
        return _result("customer", reply, cart, customer=_who(cmd.customer), walk_in_name=name, walk_in=not cmd.customer)

    if words & _HOW_MUCH or words & {"total", "ٹوٹل"}:
        return _result("none", f"🧮 {cart.summary() or 'کارٹ خالی ہے (empty)'} — کل {_rs(cart.total())}۔ "
                               f"(Total {_rs(cart.total())}.)", cart)

    if removing:
        return _result("remove", "❓ کون سی چیز ہٹانی ہے؟ (Which item should come off?)", cart, ok=False)
    unknown = cmd.unknown_name()
    missing = f"'{unknown}' نہیں ملا۔ " if unknown else ""
    return _result("none", f"❓ {missing}چیز اور مقدار بولیں، جیسے '2 kilo chawal'، یا 'cheeni hata do'، یا 'bas'۔ "
                           f"(Say an item and quantity, 'remove …', or 'bas' to finish.)", cart, ok=False)


def _who(c: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    return {"id": c.get("id"), "name": c.get("name")} if c else None
