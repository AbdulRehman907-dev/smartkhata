/// How the voice screen reads the user's replies, kept out of the widget so it can be tested.
library;

/// What a reply to "record this?" means.
enum ConfirmReply { confirm, cancel, newCommand }

final RegExp _separators = RegExp(r'[\s،۔.,!?؟]+');
final RegExp _anyDigit = RegExp(r'[0-9۰-۹٠-٩]');
final RegExp _numberToken = RegExp(r'^[0-9۰-۹٠-٩]+$');
final RegExp _phoneToken = RegExp(r'^\+?[0-9۰-۹]{10,13}$');

List<String> _words(String text) =>
    text.toLowerCase().split(_separators).where((w) => w.isNotEmpty).toList();

/// Whole-word match, so "no" does not fire inside "note" and "karo" not inside "mat karo".
bool hasPhrase(String text, List<String> phrases) {
  final padded = ' ${_words(text).join(' ')} ';
  return phrases.any((p) => padded.contains(' $p '));
}

const _cancelPhrases = ['nahi', 'nahin', 'no', 'cancel', 'mansookh', 'roko', 'mitao', 'mat',
    'نہیں', 'نہ', 'منسوخ', 'روکو', 'مت'];
const _confirmPhrases = ['haan', 'han', 'ji', 'ji haan', 'yes', 'ok', 'okay', 'theek hai', 'thik hai',
    'record karo', 'kar do', 'kardo', 'confirm', 'ہاں', 'جی', 'جی ہاں', 'ریکارڈ کرو', 'ٹھیک ہے', 'کر دو', 'اوکے'];
// Every word of a yes must be one of these, so "stock check kar do" or
// "theek hai Ali ne 5000 diye" is a new command, not a yes to the action on screen.
const _yesWords = {'haan', 'han', 'haa', 'ji', 'jee', 'yes', 'ok', 'okay', 'theek', 'thik', 'hai', 'he',
    'record', 'karo', 'kar', 'kardo', 'do', 'dein', 'confirm', 'bilkul', 'zaroor', 'please', 'sahi',
    'ہاں', 'جی', 'ٹھیک', 'ہے', 'ریکارڈ', 'کرو', 'کر', 'دو', 'دیں', 'بالکل', 'ضرور', 'صحیح', 'اوکے'};

/// Cancel wins ("mat karo", "haan nahi"). A yes is a short reply made only of yes words.
ConfirmReply classifyConfirmReply(String text) {
  if (hasPhrase(text, _cancelPhrases)) return ConfirmReply.cancel;
  final words = _words(text);
  if (words.isNotEmpty && words.every(_yesWords.contains) && hasPhrase(text, _confirmPhrases)) {
    return ConfirmReply.confirm;
  }
  return ConfirmReply.newCommand;
}

const _numberWords = {
  'ek', 'aik', 'do', 'teen', 'char', 'chaar', 'panch', 'paanch', 'chhe', 'che', 'chay', 'saat', 'aath', 'nau', 'das',
  'gyarah', 'gyara', 'barah', 'bara', 'terah', 'tera', 'chaudah', 'chauda', 'pandrah', 'pandra', 'solah', 'sola',
  'satrah', 'satra', 'atharah', 'athara', 'unees', 'bees', 'pachees', 'tees', 'chalees', 'pachas', 'pachaas',
  'saath', 'sattar', 'assi', 'nabbe', 'sau', 'so', 'hazar', 'hazaar', 'lakh', 'crore', 'karor',
  'aadha', 'adha', 'dedh', 'derh', 'dhai', 'dhaai', 'saarhe', 'sarhe', 'sawa', 'pone', 'paune',
  'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'twenty', 'fifty',
  'hundred', 'thousand',
  'ایک', 'دو', 'تین', 'چار', 'پانچ', 'چھ', 'سات', 'آٹھ', 'نو', 'دس', 'گیارہ', 'بارہ', 'تیرہ', 'چودہ', 'پندرہ',
  'سولہ', 'سترہ', 'اٹھارہ', 'انیس', 'بیس', 'پچیس', 'تیس', 'چالیس', 'پچاس', 'ساٹھ', 'ستر', 'اسی', 'نوے',
  'سو', 'س', 'ہزار', 'لاکھ', 'کروڑ', 'آدھا', 'ڈیڑھ', 'ڈھائی', 'ساڑھے', 'سوا', 'پونے',
};
const _moneyWords = {'rupay', 'rupaye', 'rupees', 'rupee', 'rs', 'روپے', 'روپیہ', 'روپئے'};
// Words that make a reply a new command rather than a name ("Ali ka khata batao").
const _commandWords = {
  'becho', 'bech', 'diye', 'diya', 'di', 'de', 'dena', 'karo', 'kar', 'batao', 'bata', 'check', 'add', 'lagao',
  'bhejo', 'bhej', 'likho', 'stock', 'rate', 'khata', 'hisaab', 'hisab', 'balance', 'phone', 'call', 'whatsapp',
  'udhaar', 'udhar', 'tankhwah', 'hazri', 'hazari', 'bill', 'kitna', 'kitni', 'kitne', 'kya', 'sale', 'kharcha',
  'بیچو', 'دیے', 'دیا', 'دے', 'کرو', 'بتاؤ', 'لگاؤ', 'بھیجو', 'لکھو', 'اسٹاک', 'ریٹ', 'کھاتہ', 'حساب', 'ادھار',
  'تنخواہ', 'حاضری', 'بل', 'کتنا', 'کتنی', 'کتنے', 'کیا', 'سیل', 'خرچہ',
};

/// The questions about a new customer's details that this app answers. Every request says so, and the server asks
/// only these (an older app gets none).
const customerDetailQuestions = ['ASK_PHONE', 'ASK_ADDRESS', 'ASK_OPENING_BALANCE'];

// The word put before an answer, so the server reads it as that detail: "... number 0300...", "... pata Main Bazar".
const _answerLabels = {'ASK_PHONE': 'number', 'ASK_ADDRESS': 'pata', 'ASK_OPENING_BALANCE': 'purana udhaar'};
const _skipWords = {'nahi', 'nahin', 'nhi', 'naheen', 'nai', 'no', 'none', 'skip', 'koi', 'نہیں', 'نئیں', 'کوئی'};
// Digits said as words when reading out a phone number (English, also heard in Urdu script; Urdu; Punjabi).
const _digitWords = {
  'zero', 'zeero', 'sifar', 'sifr', 'صفر', 'زیرو', 'one', 'ek', 'aik', 'ik', 'ikk', 'ون', 'ایک', 'اک', 'two', 'do',
  'ٹو', 'دو', 'three', 'teen', 'tin', 'tinn', 'تھری', 'تین', 'تن', 'four', 'char', 'chaar', 'فور', 'چار', 'five',
  'panch', 'paanch', 'panj', 'فائیو', 'پانچ', 'پنج', 'six', 'chay', 'chhe', 'che', 'سکس', 'چھ', 'چھے', 'seven', 'saat',
  'sat', 'satt', 'سیون', 'سات', 'ست', 'eight', 'aath', 'atth', 'ایٹ', 'آٹھ', 'اٹھ', 'nine', 'nau', 'نائن', 'نو',
  'double', 'ڈبل', 'triple', 'ٹرپل',
};
const _zeroOrRepeat = {'zero', 'zeero', 'sifar', 'sifr', 'صفر', 'زیرو', 'double', 'ڈبل', 'triple', 'ٹرپل'};
const _udhaarWords = {'udhaar', 'udhar', 'baqaya', 'hai', 'he', 'ادھار', 'بقایا', 'ہے'};
// Goods said with a quantity are a sale, never an address ("Ali ko 2 kilo cheeni do").
const _unitWords = {'kilo', 'kg', 'gram', 'gm', 'litre', 'liter', 'packet', 'dozen', 'darjan', 'کلو', 'گرام', 'لیٹر',
    'پیکٹ', 'درجن'};
const _stopPhrases = ['cancel', 'mansookh', 'rehne do', 'chhoro', 'stop', 'منسوخ', 'رہنے دو', 'چھوڑو'];

/// Does this reply end the customer questions, saving nothing? "nahi" only skips one question.
bool stopsQuestions(String text) => hasPhrase(text, _stopPhrases);

/// The command so far with the answer added, after the question's word for a customer detail.
String joinFollowUp(String base, String reply, String? kind) {
  final label = _answerLabels[kind];
  return label == null ? '$base $reply' : '$base $label $reply';
}

/// Can this reply answer the pending question? "how much?" (ASK_AMOUNT) takes only an amount
/// ("teen sau", "500 rupay"); "who?" (ASK_NAME) takes a short name or a phone number.
/// The customer questions take a phone number, an address or an old udhaar, or "nahi" to skip one.
/// Anything else is a new command: "2 kilo chawal becho" is not an amount.
bool looksLikeFollowUpAnswer(String text, String? kind) {
  final words = _words(text);
  if (words.isEmpty) return false;
  if (customerDetailQuestions.contains(kind)) return _answersCustomerQuestion(text, words, kind!);
  if (words.length > 4) return false;
  if (kind == 'ASK_AMOUNT') {
    var hasNumber = false;
    for (final w in words) {
      if (_numberToken.hasMatch(w) || _numberWords.contains(w)) {
        hasNumber = true;
      } else if (!_moneyWords.contains(w)) {
        return false;
      }
    }
    return hasNumber;
  }
  if (kind == 'ASK_NAME') {
    if (words.length == 1 && _phoneToken.hasMatch(words.first)) return true;
    return !_anyDigit.hasMatch(text) && !words.any(_commandWords.contains);
  }
  return false;
}

bool _answersCustomerQuestion(String text, List<String> words, String kind) {
  if (words.every(_skipWords.contains)) return true;
  switch (kind) {
    case 'ASK_PHONE':
      // Direction marks from an Urdu keyboard or recogniser go; a spoken "zero" before the digits often comes out
      // as the letter ز ("ز3006945907" for 0300 6945907, build 8 phone)
      final joined = text
          .replaceAll(RegExp('[\\s\\-\u200e\u200f\u202a-\u202e\u2066-\u2069]'), '')
          .replaceFirst(RegExp('^ز(?=[0-9۰-۹])'), '0');
      if (_phoneToken.hasMatch(joined)) return true;
      // "zero three double zero ...": the server turns the words into digits
      if (words.length >= 3 && words.any(_zeroOrRepeat.contains) &&
          words.every((w) => _digitWords.contains(w) || RegExp(r'^[0-9۰-۹]+$').hasMatch(w))) {
        return true;
      }
      // Part of a number ("300ز", "0300 12"): still the answer, so the server can ask for all 11 digits
      return words.length <= 4 && RegExp(r'^\+?[03۰۳]').hasMatch(joined) && _anyDigit.hasMatch(text) &&
          !words.any((w) => _commandWords.contains(w) || _unitWords.contains(w) || _moneyWords.contains(w));
    case 'ASK_ADDRESS':
      // "ek sau ikasi bata 2 x block": "bata" between numbers is the slash of a house number (181/2), not "tell"
      bool isNumber(String w) => _numberToken.hasMatch(w) || _numberWords.contains(w);
      // ("bata do" alone, with no number before it, is still "tell me")
      bool houseSlash(int i) => (words[i] == 'bata' || words[i] == 'بتا') && i + 1 < words.length &&
          isNumber(words[i + 1]) && words.take(i).any(isNumber);
      return words.length <= 12 &&
          !Iterable.generate(words.length).any((i) =>
              (_commandWords.contains(words[i]) && !houseSlash(i)) || _unitWords.contains(words[i]));
    default: // ASK_OPENING_BALANCE: an amount with "udhaar hai" or "rupay" around it, or "koi udhaar nahi"
      return words.length <= 6 &&
          words.any((w) => _numberToken.hasMatch(w) || _numberWords.contains(w) || _skipWords.contains(w)) &&
          words.every((w) => _numberToken.hasMatch(w) || _numberWords.contains(w) || _moneyWords.contains(w) ||
              _udhaarWords.contains(w) || _skipWords.contains(w));
  }
}

// Replies that start with one of these say why nothing was done.
const _problemMarks = ['⚠', '⛔', '🚫', '❓', '↩', '📦', '🕒'];

/// Green tick or red cross in the history. The server says so in 'ok'; for an older server,
/// refusals, questions, warnings and failures count as not done.
bool isSuccessfulResult(Map<String, dynamic> res) {
  final ok = res['ok'];
  if (ok is bool) return ok;
  final intent = (res['intent'] ?? '').toString().toUpperCase();
  if (intent.isEmpty || const {'UNKNOWN', 'UNAVAILABLE', 'NOT_SAVED'}.contains(intent)) return false;
  if (res['refused'] == true || res['follow_up_prompt'] != null) return false;
  final reply = (res['reply'] ?? '').toString().trimLeft();
  return !_problemMarks.any(reply.startsWith);
}

/// The server's reason without the exception's name ("HttpException: Not saved: ..." -> "Not saved: ...").
String voiceErrorText(Object e) => e.toString().replaceAll(RegExp(r'\w*Exception: '), '').trim();

/// How long the mic waits after the last word before it sends what it heard. People pause between the groups of a
/// phone number ("0300 ... 694 ... 5907") and while giving an address, so those answers get longer; a short pause
/// sent only "ز300" of a number on the build 8 phone.
Duration pauseBeforeSending(String? questionKind) {
  if (questionKind == 'ASK_PHONE') return const Duration(seconds: 4);
  if (customerDetailQuestions.contains(questionKind)) return const Duration(seconds: 3);
  return const Duration(milliseconds: 1600);
}
