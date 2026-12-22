import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:smart_khata_app/core/speech_engine.dart';
import 'package:smart_khata_app/core/whisper_engine_io.dart';

Uint8List tone(double amplitude, int samples) {
  final b = ByteData(samples * 2);
  for (var i = 0; i < samples; i++) {
    b.setInt16(i * 2, ((i.isEven ? 1 : -1) * amplitude * 32767).round(), Endian.little);
  }
  return b.buffer.asUint8List();
}

void main() {
  const chunk = Duration(milliseconds: 100);

  test('loudness of 16-bit audio', () {
    expect(pcmLoudness(tone(0, 1600)), 0);
    expect(pcmLoudness(tone(0.5, 1600)), closeTo(0.5, 0.001));
    expect(pcmLoudness(Uint8List(0)), 0);
  });

  test('a pause after speech ends the command', () {
    final e = EndOfSpeech(pauseFor: const Duration(milliseconds: 1600));
    for (var i = 0; i < 3; i++) {
      expect(e.feed(0.002, chunk), isFalse); // room noise
    }
    for (var i = 0; i < 10; i++) {
      expect(e.feed(0.2, chunk), isFalse); // speaking
    }
    for (var i = 0; i < 15; i++) {
      expect(e.feed(0.003, chunk), isFalse); // short pause between words
    }
    expect(e.feed(0.003, chunk), isTrue); // 1.6 s quiet
    expect(e.spoke, isTrue);
  });

  test('a short pause between words does not end it', () {
    final e = EndOfSpeech(pauseFor: const Duration(milliseconds: 1600));
    for (var i = 0; i < 3; i++) {
      e.feed(0.002, chunk);
    }
    e.feed(0.2, chunk);
    for (var i = 0; i < 8; i++) {
      expect(e.feed(0.003, chunk), isFalse);
    }
    e.feed(0.2, chunk); // speaking again
    for (var i = 0; i < 15; i++) {
      expect(e.feed(0.003, chunk), isFalse);
    }
  });

  test('nobody speaks: listening ends after six seconds', () {
    final e = EndOfSpeech(pauseFor: const Duration(milliseconds: 1600));
    var ended = false;
    var n = 0;
    while (!ended && n < 100) {
      ended = e.feed(0.004, chunk);
      n++;
    }
    expect(ended, isTrue);
    expect(n, 60);
    expect(e.spoke, isFalse);
  });

  test('a noisy shop raises the bar for speech', () {
    final e = EndOfSpeech(pauseFor: const Duration(milliseconds: 500));
    for (var i = 0; i < 3; i++) {
      e.feed(0.05, chunk); // loud room
    }
    e.feed(0.08, chunk); // the room, not speech
    expect(e.spoke, isFalse);
    e.feed(0.3, chunk);
    expect(e.spoke, isTrue);
  });

  test("Whisper's sound notes are not words", () {
    expect(cleanHeard(' [music] دو کلو چینی (cough) '), 'دو کلو چینی');
    expect(cleanHeard('[BLANK_AUDIO]'), '');
  });

  test('the prompt starts in Urdu and lists the shop products once', () {
    final p = whisperPrompt(['چینی', 'Sugar', 'چینی', ' ', 'chol']);
    expect(p.startsWith('دو کلو چینی'), isTrue);
    expect('Sugar'.allMatches(p).length, 1);
    expect(p.contains('chol'), isTrue);
    expect(whisperPrompt(List.generate(100, (i) => 'p$i')).contains('p40'), isFalse);
  });

  test('the phone recogniser is the default; the shop can switch to Whisper base', () async {
    SharedPreferences.setMockInitialValues({});
    expect(await SpeechSettings.model(), 'base');
    expect(await SpeechSettings.engine(), 'phone');
    expect((await createSpeechEngine()).label, 'Phone');
    await SpeechSettings.save(engine: 'whisper');
    expect(await SpeechSettings.engine(), 'whisper');
    expect(createWhisperEngine('tiny', 'x').label, contains('tiny'));
    expect(createWhisperEngine('base', 'x').detectsEndOfSpeech, isTrue);
  });

  test('the model download shows how far it is', () {
    expect(downloadStatus(0, 147951465), contains('0% of 148 MB'));
    expect(downloadStatus(73975732, 147951465), contains('49%'));
    expect(downloadStatus(200000000, 147951465), contains('100%')); // never above 100
    expect(downloadStatus(5, 0), contains('0%'));
  });
}
