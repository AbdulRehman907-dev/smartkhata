/// The web build has no on-phone Whisper (it needs native code): the browser's recogniser is used there.
library;

import 'speech_engine.dart';

const bool available = false;

SpeechEngine createWhisperEngine(String model, String prompt) => PhoneSpeechEngine();
