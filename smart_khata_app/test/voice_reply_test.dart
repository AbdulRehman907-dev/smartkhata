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
