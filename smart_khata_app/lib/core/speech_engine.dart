/// Speech to text for the voice screens (22 Dec 2026).
///
/// Two engines behind one interface:
///  * [WhisperSpeechEngine] (chosen on the voice screen; Android only): OpenAI's open Whisper model running on the phone itself through
///    whisper.cpp. Nothing is sent anywhere; the model (tiny 75 MB or base 142 MB) downloads once and is kept.
///  * [PhoneSpeechEngine] (default): the phone's own recogniser (speech_to_text), also used by the web build.
///    Whisper stays a choice until its accuracy on spoken shop commands is measured.
///
/// The text either engine hears goes to the server's command reader exactly as before.
library;

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:speech_to_text/speech_recognition_result.dart';
import 'package:speech_to_text/speech_to_text.dart' as stt;

import 'whisper_engine_stub.dart' if (dart.library.io) 'whisper_engine_io.dart' as whisper;

/// [words] is everything heard so far; [isFinal] marks the end of the command.
typedef HeardCallback = void Function(String words, bool isFinal);

abstract class SpeechEngine {
  /// Shown on the voice screen ("Smart Khata (Whisper tiny)", "Phone").
  String get label;

  /// True when the engine itself decides when the speaker has finished (Whisper): the screens then do not end
  /// listening on their own timers.
  bool get detectsEndOfSpeech;

  /// Microphone permission and, for Whisper, the model on the phone. [onStatus] gets short progress messages
  /// ("Downloading the speech model once, 75 MB ..."); [onDone] is called when listening ends by itself.
  Future<bool> initialize({void Function(String message)? onStatus, void Function()? onDone, void Function()? onError});

  /// [lang] is 'ur' or 'en'. [pauseFor] is the silence that ends a command (Whisper only; the phone's recogniser
  /// keeps its own rules).
  Future<void> listen({
    required String lang,
    required HeardCallback onResult,
    Duration listenFor = const Duration(seconds: 20),
    Duration pauseFor = const Duration(milliseconds: 1600),
  });

  /// Stops listening; returns the final text when the engine only knows it at the end (Whisper), else null.
  Future<String?> stop();

  Future<void> dispose();
}

class PhoneSpeechEngine implements SpeechEngine {
  final stt.SpeechToText _speech = stt.SpeechToText();
  void Function()? _onDone;

  @override
  String get label => 'Phone';

  @override
  bool get detectsEndOfSpeech => false;

  @override
  Future<bool> initialize({void Function(String message)? onStatus, void Function()? onDone, void Function()? onError}) {
    _onDone = onDone;
    return _speech.initialize(
      onStatus: (s) {
        if (s == 'done' || s == 'notListening') _onDone?.call();
      },
      onError: (_) => onError?.call(),
    );
  }

  @override
  Future<void> listen({
    required String lang,
    required HeardCallback onResult,
    Duration listenFor = const Duration(seconds: 20),
    Duration pauseFor = const Duration(milliseconds: 1600),
  }) {
    return _speech.listen(
      listenOptions: stt.SpeechListenOptions(
        localeId: lang == 'en' ? 'en_US' : 'ur_PK',
        listenFor: listenFor,
        pauseFor: pauseFor > const Duration(seconds: 2) ? pauseFor : const Duration(seconds: 2),
        cancelOnError: true,
        partialResults: true,
      ),
      onResult: (SpeechRecognitionResult r) => onResult(r.recognizedWords, r.finalResult),
    );
  }

  @override
  Future<String?> stop() async {
    await _speech.stop();
    return null;
  }

  @override
  Future<void> dispose() => _speech.stop();
}

/// Which engine and which Whisper size the shop chose (Settings on the voice screen).
class SpeechSettings {
  static const engineKey = 'speech_engine'; // 'whisper' | 'phone'
  static const modelKey = 'speech_model'; // 'tiny' | 'base'

  /// Whisper runs only in the phone app; the web build uses the browser's recogniser.
  static bool get whisperAvailable => whisper.available && !kIsWeb;

  static Future<String> engine() async {
    final p = await SharedPreferences.getInstance();
    final e = p.getString(engineKey) ?? 'phone';
    return (e == 'whisper' && whisperAvailable) ? 'whisper' : 'phone';
  }

  // base: Urdu word errors 51% against tiny's 66% on FLEURS (22 Dec 2026)
  static Future<String> model() async => (await SharedPreferences.getInstance()).getString(modelKey) ?? 'base';

  static Future<void> save({String? engine, String? model}) async {
    final p = await SharedPreferences.getInstance();
    if (engine != null) await p.setString(engineKey, engine);
    if (model != null) await p.setString(modelKey, model);
  }
}

/// Words Whisper should expect: the shop's products in Urdu and English, and everyday command words. Whisper copies
/// the prompt's script and style, so it starts with an Urdu sentence.
String whisperPrompt(Iterable<String> productWords) {
  final words = <String>{};
  for (final w in productWords) {
    final t = w.trim();
    if (t.isNotEmpty) words.add(t);
    if (words.length >= 40) break;
  }
  const base = 'دو کلو چینی، ایک لیٹر تیل، آدھا کلو دال، کھاتے میں لکھ دو، بس۔';
  return words.isEmpty ? base : '$base ${words.join('، ')}';
}

/// Whisper's notes for sounds ("[music]", "(cough)") and stray marks are not words.
String cleanHeard(String text) => text
    .replaceAll(RegExp(r'\[[^\]]*\]|\([^)]*\)|\*[^*]*\*'), ' ')
    .replaceAll(RegExp(r'\s+'), ' ')
    .trim();

/// The engine the shop chose. [vocabulary]: product names to help Whisper.
Future<SpeechEngine> createSpeechEngine({Iterable<String> vocabulary = const []}) async {
  if (await SpeechSettings.engine() == 'whisper') {
    return whisper.createWhisperEngine(await SpeechSettings.model(), whisperPrompt(vocabulary));
  }
  return PhoneSpeechEngine();
}
