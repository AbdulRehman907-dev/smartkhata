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

/// Can this reply answer the pending question? "how much?" (ASK_AMOUNT) takes only an amount
/// ("teen sau", "500 rupay"); "who?" (ASK_NAME) takes a short name or a phone number.
/// Anything else is a new command: "2 kilo chawal becho" is not an amount.
bool looksLikeFollowUpAnswer(String text, String? kind) {
  final words = _words(text);
  if (words.isEmpty || words.length > 4) return false;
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
