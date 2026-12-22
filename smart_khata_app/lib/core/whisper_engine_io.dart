/// Whisper on the phone (whisper.cpp through whisper_ggml): the microphone's audio is transcribed while the
/// shopkeeper speaks, and a pause after speech ends the command.
library;

import 'dart:async';
import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:record/record.dart';
import 'package:whisper_ggml/whisper_ggml.dart';

import 'speech_engine.dart';

const bool available = true;

SpeechEngine createWhisperEngine(String model, String prompt) =>
    WhisperSpeechEngine(model == 'tiny' ? WhisperModel.tiny : WhisperModel.base, prompt);

/// "Downloading the speech model once: 42% of 148 MB"
String downloadStatus(int got, int size) {
  final percent = size == 0 ? 0 : (got * 100 ~/ size).clamp(0, 100);
  return 'Downloading the speech model once: $percent% of ${(size / 1e6).round()} MB / '
      'ماڈل ایک بار ڈاؤن لوڈ ہو رہا ہے';
}

/// Loudness of 16-bit little-endian PCM audio, 0 to 1.
double pcmLoudness(Uint8List bytes) {
  final data = ByteData.sublistView(bytes);
  final n = bytes.length ~/ 2;
  if (n == 0) return 0;
  var sum = 0.0;
  for (var i = 0; i < n; i++) {
    final s = data.getInt16(i * 2, Endian.little) / 32768.0;
    sum += s * s;
  }
  return math.sqrt(sum / n);
}

/// Decides from loudness alone when someone started and stopped talking. The first quarter second sets the room's
/// noise level; speech is clearly louder than that.
class EndOfSpeech {
  EndOfSpeech({required this.pauseFor, this.noSpeechFor = const Duration(seconds: 6)});

  final Duration pauseFor;
  final Duration noSpeechFor;
  double _noise = 0;
  int _noiseChunks = 0;
  bool spoke = false;
  Duration _heard = Duration.zero;
  Duration _quiet = Duration.zero;

  /// Feeds [length] of audio at [loudness]; true when listening should end.
  bool feed(double loudness, Duration length) {
    _heard += length;
    if (_heard <= const Duration(milliseconds: 250)) {
      _noise = (_noise * _noiseChunks + loudness) / (_noiseChunks + 1);
      _noiseChunks++;
      return false;
    }
    final voice = loudness > math.max(0.012, _noise * 3);
    if (voice) {
      spoke = true;
      _quiet = Duration.zero;
      return false;
    }
    _quiet += length;
    return spoke ? _quiet >= pauseFor : _heard >= noSpeechFor;
  }
}

class WhisperSpeechEngine implements SpeechEngine {
  WhisperSpeechEngine(this.model, this.prompt);

  final WhisperModel model;
  final String prompt;
  final WhisperController _whisper = WhisperController();
  AudioRecorder? _mic; // made on first use (it talks to the phone)
  AudioRecorder get _recorder => _mic ??= AudioRecorder();
  WhisperLiveSession? _session;
  StreamSubscription<String>? _partials;
  Timer? _limit;
  HeardCallback? _onResult;
  void Function()? _onDone;
  void Function()? _onError;
  String _last = '';
  bool _active = false;

  @override
  String get label => 'Smart Khata (Whisper ${model.modelName})';

  @override
  bool get detectsEndOfSpeech => true;

  @override
  Future<bool> initialize({void Function(String message)? onStatus, void Function()? onDone, void Function()? onError}) async {
    _onDone = onDone;
    _onError = onError;
    if (!await _recorder.hasPermission()) return false;
    final path = await _whisper.getPath(model);
    if (!File(path).existsSync() || File(path).lengthSync() != model.sizeBytes) {
      onStatus?.call(downloadStatus(0, model.sizeBytes));
      // The download takes minutes on mobile data: show how far it is, from the size of the unfinished file
      final partial = File('$path.download');
      final progress = Timer.periodic(const Duration(seconds: 2), (_) {
        if (partial.existsSync()) onStatus?.call(downloadStatus(partial.lengthSync(), model.sizeBytes));
      });
      try {
        await _whisper.downloadModel(model);
      } catch (_) {
        onStatus?.call('Could not download the speech model: check the internet and try again. / '
            'ماڈل ڈاؤن لوڈ نہیں ہوا، انٹرنیٹ دیکھ کر دوبارہ کوشش کریں۔');
        return false;
      } finally {
        progress.cancel();
      }
    }
    return true;
  }

  @override
  Future<void> listen({
    required String lang,
    required HeardCallback onResult,
    Duration listenFor = const Duration(seconds: 20),
    Duration pauseFor = const Duration(milliseconds: 1600),
  }) async {
    await _finishing; // the command before is still being written down
    if (_active) return;
    _active = true;
    _onResult = onResult;
    _last = '';
    final ends = EndOfSpeech(pauseFor: pauseFor);
    try {
      final audio = await _recorder.startStream(
        const RecordConfig(encoder: AudioEncoder.pcm16bits, sampleRate: 16000, numChannels: 1),
      );
      final watched = audio.map((chunk) {
        final length = Duration(microseconds: chunk.length * 1000000 ~/ 32000);
        if (_active && ends.feed(pcmLoudness(chunk), length)) scheduleMicrotask(() => _finish(report: true));
        return chunk;
      });
      _session = await _whisper.transcribeLive(
        model: model,
        pcm16Stream: watched,
        lang: lang == 'en' ? 'en' : 'ur', // Punjabi is written in Urdu script, which the command reader knows
        initialPrompt: prompt,
        suppressNonSpeechTokens: true,
        keepModelLoaded: true, // the next command starts without loading the model again
      );
      _partials = _session!.partials.listen((text) {
        _last = cleanHeard(text);
        if (_active && _last.isNotEmpty) _onResult?.call(_last, false);
      });
      _limit = Timer(listenFor, () => _finish(report: true));
    } catch (_) {
      _active = false;
      await _recorder.stop().catchError((_) => null);
      _onError?.call();
    }
  }

  Future<String>? _finishing;

  /// Ends listening once: a tap on the mic while Whisper is already finishing waits for the same full text.
  Future<String> _finish({required bool report}) {
    final running = _finishing;
    if (running != null) return running;
    if (!_active) return Future.value(_last);
    return _finishing = _end(report: report).whenComplete(() => _finishing = null);
  }

  Future<String> _end({required bool report}) async {
    _active = false;
    _limit?.cancel();
    try {
      await _recorder.stop();
    } catch (_) {}
    var text = _last;
    try {
      final done = await _session?.stop();
      if (done != null && cleanHeard(done).isNotEmpty) text = cleanHeard(done);
    } catch (_) {}
    await _partials?.cancel();
    _session = null;
    _last = text;
    if (report) {
      _onResult?.call(text, true);
      _onDone?.call();
    }
    return text;
  }

  @override
  Future<String?> stop() => _finish(report: false);

  @override
  Future<void> dispose() async {
    await _finish(report: false);
    await _mic?.dispose();
    await _whisper.releaseModel();
  }
}
