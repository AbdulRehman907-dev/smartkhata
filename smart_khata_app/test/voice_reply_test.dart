import 'package:flutter_test/flutter_test.dart';
import 'package:smart_khata_app/core/api_client.dart';
import 'package:smart_khata_app/core/voice_reply.dart';

void main() {
  group('Reply to "record this?"', () {
    test('a short yes confirms', () {
      for (final t in ['haan', 'Haan ji', 'ji haan record karo', 'theek hai', 'kar do', 'yes',
          'ہاں', 'جی ہاں', 'ٹھیک ہے', 'کر دو']) {
        expect(classifyConfirmReply(t), ConfirmReply.confirm, reason: t);
      }
    });

    test('cancel wins, even next to a yes', () {
      for (final t in ['nahi', 'cancel karo', 'mat karo', 'haan nahi', 'نہیں', 'منسوخ کرو', 'مت کرو']) {
        expect(classifyConfirmReply(t), ConfirmReply.cancel, reason: t);
      }
    });

    test('a new command is never taken as a yes to the action on screen', () {
      for (final t in [
        'stock check kar do', // "kar do", but it asks for something else
        '2 kilo chawal record karo', // a new sale
        'theek hai Ali ne 5000 diye', // a yes followed by a different amount
        'Ali ko phone kar do',
        'haan 600',
        'note', // "no" inside a word
      ]) {
        expect(classifyConfirmReply(t), ConfirmReply.newCommand, reason: t);
      }
    });
  });

  group('Answer to a follow-up question', () {
    test('"how much?" takes only an amount', () {
      for (final t in ['500', '500 rupay', 'teen sau', 'paanch sau rupay', 'ڈیڑھ ہزار', '5 سو', '1,500']) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_AMOUNT'), isTrue, reason: t);
      }
      for (final t in ['2 kilo chawal becho', 'Ali ka khata batao', 'nahi', '']) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_AMOUNT'), isFalse, reason: t);
      }
    });

    test('"who?" takes a short name or a phone number', () {
      for (final t in ['Ali', 'Muhammad Aslam', 'علی حسن', '03001231500']) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_NAME'), isTrue, reason: t);
      }
      for (final t in ['2 kilo chawal becho', 'Ali ka khata batao', 'aaj ki sale kitni hui', '']) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_NAME'), isFalse, reason: t);
      }
    });
  });

  group('Answer to a customer detail question', () {
    test('the phone question takes a phone number or "nahi"', () {
      for (final t in ['03001234567', '0300 1234567', '0300-1234567', 'nahi', 'koi nahi', 'نہیں']) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_PHONE'), isTrue, reason: t);
      }
      for (final t in ['2 kilo chawal becho', 'Ali ka khata batao', '500', '']) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_PHONE'), isFalse, reason: t);
      }
    });

    test('a phone number said in words, in English, Urdu or Punjabi, answers the phone question', () {
      for (final t in [
        'zero three double zero one two three four five six seven',
        'زیرو تھری ڈبل زیرو ون ٹو تھری فور فائیو سکس سیون',
        'sifar teen sifar sifar ek do teen char panch chay saat',
        'صفر تین صفر صفر ایک دو تین چار پانچ چھ سات',
        'sifar tinn double sifar ikk do tinn chaar panj chhe satt',
        'zero three double zero',
        'nai', 'naheen', 'نئیں', 'کوئی نئیں',
      ]) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_PHONE'), isTrue, reason: t);
      }
      for (final t in ['do kilo cheeni do', 'teen packet doodh do']) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_PHONE'), isFalse, reason: t);
      }
    });

    test('zero heard as the letter ze still makes a phone answer', () {
      // build 8 phone, 15 Dec: "zero three double zero six nine four five nine zero seven" came out as
      // "ز3006945907" (ز = the first zero), and "ز300" after a pause; both went off as new commands
      for (final t in ['ز3006945907', 'ز 3006945907', 'ز300', '3006945907', '\u200f300 6945907', '\u200eز300']) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_PHONE'), isTrue, reason: t);
      }
      expect(looksLikeFollowUpAnswer('ز', 'ASK_PHONE'), isFalse);
    });

    test('bata between numbers is the slash of a house number, not "tell"', () {
      // 15 Dec: "ek sau ikasi bata 2 x block lahore" (181/2 X Block) went off as a new command
      for (final t in ['ek sau ikasi bata 2 x block lahore', 'ek sau ikasi bata do x block lahore',
          '181 bata 2 Model Town', 'ایک سو اکیاسی بتا دو ایکس بلاک لاہور']) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_ADDRESS'), isTrue, reason: t);
      }
      for (final t in ['bata do', 'Ali ka khata bata do', 'stock bata do']) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_ADDRESS'), isFalse, reason: t);
      }
    });

    test('the mic waits longer before sending while a number or detail is being said', () {
      expect(pauseBeforeSending(null), const Duration(milliseconds: 1600));
      expect(pauseBeforeSending('ASK_AMOUNT'), const Duration(milliseconds: 1600));
      expect(pauseBeforeSending('ASK_PHONE'), const Duration(seconds: 4));
      expect(pauseBeforeSending('ASK_ADDRESS'), const Duration(seconds: 3));
    });

    test('a phone number heard only in part still answers the phone question', () {
      // build 7 phone: "300ز" went to the server as a new command and the question was lost
      for (final t in ['300ز', '0300 12', '۰۳۰۰', '0300 123 45']) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_PHONE'), isTrue, reason: t);
      }
      for (final t in ['500 rupay', '3 kilo cheeni do', 'Ali ko 300 diye']) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_PHONE'), isFalse, reason: t);
      }
    });

    test('the address question takes an address, not a new command', () {
      for (final t in ['Main Bazar Sahiwal', 'gali 4 makaan 12', 'House 12 Street 4 Gulberg Lahore', 'مین بازار ساہیوال',
          'nahi']) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_ADDRESS'), isTrue, reason: t);
      }
      for (final t in ['Ali ko 2 kilo cheeni udhaar di', 'Ali ko 2 kilo cheeni do', 'aaj ki sale kitni hui',
          'Ali ka khata batao', '', List.filled(13, 'gali').join(' ')]) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_ADDRESS'), isFalse, reason: t);
      }
    });

    test('the old udhaar question takes an amount or "nahi"', () {
      for (final t in ['1500', 'pandrah sau', '1500 udhaar hai', '1500 rupay', 'nahi', 'koi udhaar nahi', 'نہیں']) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_OPENING_BALANCE'), isTrue, reason: t);
      }
      for (final t in ['2 kilo chawal becho', '']) {
        expect(looksLikeFollowUpAnswer(t, 'ASK_OPENING_BALANCE'), isFalse, reason: t);
      }
    });

    test('an answer is added with the question word in front', () {
      expect(joinFollowUp('naya customer Usman', '03001234567', 'ASK_PHONE'), 'naya customer Usman number 03001234567');
      expect(joinFollowUp('naya customer Usman', 'Main Bazar', 'ASK_ADDRESS'), 'naya customer Usman pata Main Bazar');
      expect(joinFollowUp('naya customer Usman', '1500', 'ASK_OPENING_BALANCE'),
          'naya customer Usman purana udhaar 1500');
      expect(joinFollowUp('Ali ne paise diye', '500', 'ASK_AMOUNT'), 'Ali ne paise diye 500');
    });

    test('cancel stops the questions; nahi only skips one', () {
      for (final t in ['cancel', 'cancel karo', 'rehne do', 'mansookh', 'منسوخ', 'chhoro']) {
        expect(stopsQuestions(t), isTrue, reason: t);
      }
      for (final t in ['nahi', 'Main Bazar', '1500']) {
        expect(stopsQuestions(t), isFalse, reason: t);
      }
      expect(customerDetailQuestions, ['ASK_PHONE', 'ASK_ADDRESS', 'ASK_OPENING_BALANCE']);
    });
  });

  group('Success tick in the history', () {
    test('follows the server when it says', () {
      expect(isSuccessfulResult({'intent': 'check_stock', 'reply': 'x', 'ok': false}), isFalse);
      expect(isSuccessfulResult({'intent': 'record_payment', 'reply': '✅ saved', 'ok': true}), isTrue);
    });

    test('otherwise refusals, questions, warnings and failures are not successes', () {
      for (final res in <Map<String, dynamic>>[
        {'intent': 'unknown', 'reply': 'say again'},
        {'intent': 'NOT_SAVED', 'reply': '⚠️ not saved'},
        {'intent': 'UNAVAILABLE', 'reply': 'no connection'},
        {'intent': 'run_report', 'reply': '⛔ owner only', 'refused': true},
        {'intent': 'create_order', 'reply': 'whose khata?', 'follow_up_prompt': 'ASK_NAME'},
        {'intent': 'check_price', 'reply': "⚠️ 'Surf' not found"},
        {'intent': 'record_payment', 'reply': '🚫 the command says not'},
      ]) {
        expect(isSuccessfulResult(res), isFalse, reason: res.toString());
      }
      expect(isSuccessfulResult({'intent': 'check_price', 'reply': 'Basmati Rice: Rs. 300'}), isTrue);
    });
  });

  test('error text keeps the server reason, without the exception name', () {
    expect(voiceErrorText(const ApiRefused('Not saved: only 40 kg left', 409)), 'Not saved: only 40 kg left');
    expect(voiceErrorText(Exception('Backend unreachable')), 'Backend unreachable');
  });
}
