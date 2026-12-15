import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:smart_khata_app/core/constants.dart';
import 'package:smart_khata_app/core/voice_reply.dart';
import 'package:smart_khata_app/screens/voice_command_screen.dart';

const _json = {'content-type': 'application/json'};

Map<String, dynamic> _asks(String kind) => {
      'intent': 'add_customer',
      'entities': <String, dynamic>{},
      'reply': '❓ Usman Ghani ka phone number kya hai?',
      'raw_text': '',
      'follow_up_prompt': kind,
      'ok': false,
    };

final _answer = {
  'intent': 'check_balance',
  'entities': <String, dynamic>{},
  'reply': 'Ali: Rs. 1200',
  'raw_text': '',
  'ok': true,
};

/// The voice screen with a stand-in server that gives the scripted [replies] in turn. Every body sent to
/// /api/ai/intent is kept in [sent]. The speech and voice plugins answer nothing, as on a phone without them.
Future<void> _onScreen(WidgetTester tester, List<Map<String, dynamic>> sent, List<Map<String, dynamic>> replies,
    Future<void> Function() steps) async {
  SharedPreferences.setMockInitialValues({AppConstants.userRoleKey: 'owner', AppConstants.tokenKey: 'test'});
  final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  for (final channel in ['flutter_tts', 'plugin.csdcorp.com/speech_to_text']) {
    messenger.setMockMethodCallHandler(MethodChannel(channel), (call) async => null);
    addTearDown(() => messenger.setMockMethodCallHandler(MethodChannel(channel), null));
  }
  var next = 0;
  await http.runWithClient(() async {
    await tester.pumpWidget(const MaterialApp(home: VoiceCommandScreen()));
    await tester.pump();
    await steps();
  }, () => MockClient((request) async {
        if (request.url.path == '/api/ai/intent') {
          sent.add(jsonDecode(request.body) as Map<String, dynamic>);
          return http.Response(jsonEncode(replies[next++ % replies.length]), 200, headers: _json);
        }
        return http.Response('', 400); // font downloads and anything else
      }));
}

/// Types [text] and sends it. pump(), never pumpAndSettle(): the microphone button pulses for ever.
Future<void> _say(WidgetTester tester, String text) async {
  await tester.enterText(find.byType(TextField), text);
  await tester.pump(const Duration(milliseconds: 500)); // the screen scrolls the text box into view
  await tester.ensureVisible(find.byIcon(Icons.send_rounded));
  await tester.pump();
  await tester.tap(find.byIcon(Icons.send_rounded));
  for (var i = 0; i < 5; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
}

void main() {
  testWidgets('every request says which questions the app can answer', (tester) async {
    final sent = <Map<String, dynamic>>[];
    await _onScreen(tester, sent, [_answer], () => _say(tester, 'Ali ka khata batao'));
    expect(sent.single['context']['can_answer'], customerDetailQuestions);
  });

  testWidgets('an answer is added to the sentence with the question word', (tester) async {
    final sent = <Map<String, dynamic>>[];
    await _onScreen(tester, sent, [_asks('ASK_PHONE'), _asks('ASK_ADDRESS'), _answer], () async {
      await _say(tester, 'naya customer Usman Ghani');
      await _say(tester, '03001234567');
      await _say(tester, 'Main Bazar');
    });
    expect(sent.map((b) => b['text']), [
      'naya customer Usman Ghani',
      'naya customer Usman Ghani number 03001234567',
      'naya customer Usman Ghani number 03001234567 pata Main Bazar',
    ]);
  });

  testWidgets('a number heard with zero as the letter ze answers the phone question', (tester) async {
    // build 8 phone, 15 Dec: "ز300" went off as a new command and came back unknown
    final sent = <Map<String, dynamic>>[];
    await _onScreen(tester, sent, [_asks('ASK_NAME'), _asks('ASK_PHONE'), _asks('ASK_PHONE'), _asks('ASK_ADDRESS')],
        () async {
      await _say(tester, 'نیا کسٹمر ایڈ کرو');
      await _say(tester, 'عبداللہ');
      await _say(tester, 'ز300');
      await _say(tester, 'ز3006945907');
    });
    expect(sent.map((b) => b['text']).skip(2), [
      'نیا کسٹمر ایڈ کرو عبداللہ number ز300',
      'نیا کسٹمر ایڈ کرو عبداللہ number ز300 number ز3006945907',
    ]);
  });

  testWidgets('nahi answers a question', (tester) async {
    final sent = <Map<String, dynamic>>[];
    await _onScreen(tester, sent, [_asks('ASK_PHONE'), _asks('ASK_ADDRESS')], () async {
      await _say(tester, 'naya customer Usman Ghani');
      await _say(tester, 'nahi');
    });
    expect(sent.last['text'], 'naya customer Usman Ghani number nahi');
  });

  testWidgets('a new command during the questions is sent on its own', (tester) async {
    final sent = <Map<String, dynamic>>[];
    await _onScreen(tester, sent, [_asks('ASK_ADDRESS'), _answer], () async {
      await _say(tester, 'naya customer Usman Ghani 03001234567');
      await _say(tester, 'Ali ko 2 kilo cheeni udhaar di');
    });
    expect(sent.last['text'], 'Ali ko 2 kilo cheeni udhaar di');
  });

  testWidgets('cancel stops the questions without sending', (tester) async {
    final sent = <Map<String, dynamic>>[];
    await _onScreen(tester, sent, [_asks('ASK_PHONE'), _answer], () async {
      await _say(tester, 'naya customer Usman Ghani');
      await _say(tester, 'cancel');
      expect(sent, hasLength(1));
      await _say(tester, 'Ali ka khata batao');
    });
    expect(sent.map((b) => b['text']), ['naya customer Usman Ghani', 'Ali ka khata batao']);
  });
}
