import 'dart:async';
import 'dart:io';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'constants.dart';
import 'database_helper.dart';
import 'sync_manager.dart';

/// Sends records saved offline by itself once the server can be reached again (SRS UC-10, FR-13). While the app is
/// open it looks every [every]; it also looks as soon as the app comes back to the front. With no internet nothing
/// is sent and nothing is lost; if the server is reachable but the send fails, the wait doubles from 30 s to 15 min.
class AutoSync with WidgetsBindingObserver {
  AutoSync({
    this.signedIn = _hasLogin,
    this.hasPending = _pendingRecords,
    this.reachable = _serverReachable,
    this.push = _push,
    this.onSent = _tell,
    this.now = DateTime.now,
    this.every = const Duration(seconds: 20),
  });

  static final AutoSync instance = AutoSync();

  /// Shows the result over whatever screen is open.
  static final messenger = GlobalKey<ScaffoldMessengerState>();

  final Future<bool> Function() signedIn;
  final Future<bool> Function() hasPending;
  final Future<bool> Function() reachable;
  final Future<SyncResult> Function() push;
  final void Function(SyncResult) onSent;
  final DateTime Function() now;
  final Duration every;

  static const _firstWait = 30, _longestWait = 900;
  Timer? _timer;
  bool _busy = false;
  bool _wasOffline = false;
  int _wait = _firstWait;
  DateTime? _notBefore;

  void start() {
    if (kIsWeb) return; // the web version keeps no offline records
    WidgetsBinding.instance.addObserver(this);
    _run();
  }

  void _run() {
    _timer?.cancel();
    _timer = Timer.periodic(every, (_) => check());
    check(fresh: true);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _run();
    if (state == AppLifecycleState.paused) _timer?.cancel();
  }

  /// [fresh] forgets an earlier failure, so the records are tried now.
  Future<void> check({bool fresh = false}) async {
    if (_busy) return;
    _busy = true;
    try {
      if (!await signedIn() || !await hasPending()) return;
      if (!await reachable()) {
        _wasOffline = true;
        return;
      }
      if (fresh || _wasOffline) {
        _wait = _firstWait;
        _notBefore = null;
      }
      _wasOffline = false;
      if (_notBefore != null && now().isBefore(_notBefore!)) return;
      try {
        final sent = await push();
        _wait = _firstWait;
        _notBefore = null;
        onSent(sent);
      } catch (_) {
        _notBefore = now().add(Duration(seconds: _wait));
        _wait = (_wait * 2).clamp(_firstWait, _longestWait);
      }
    } catch (_) {
      // the phone's storage was busy: the next look tries again
    } finally {
      _busy = false;
    }
  }

  static Future<bool> _hasLogin() async =>
      ((await SharedPreferences.getInstance()).getString(AppConstants.tokenKey) ?? '').isNotEmpty;

  static Future<bool> _pendingRecords() => DatabaseHelper.instance.hasPendingRecords();

  static Future<bool> _serverReachable() async {
    final custom = (await SharedPreferences.getInstance()).getString(AppConstants.customServerUrlKey)?.trim() ?? '';
    for (final url in {if (custom.isNotEmpty) custom, AppConstants.baseUrl}) {
      try {
        final u = Uri.parse(url);
        (await Socket.connect(u.host, u.port, timeout: const Duration(seconds: 5))).destroy();
        return true;
      } catch (_) {
        continue;
      }
    }
    return false;
  }

  static Future<SyncResult> _push() async {
    final sent = await SyncManager().pushPending();
    try {
      await SyncManager().pullCatalogue();
    } catch (_) {
      // the records are sent; fresh stock and balances come with the next screen that loads
    }
    return sent;
  }

  static void _tell(SyncResult r) {
    if (r.sent == 0 && r.failed == 0) return;
    messenger.currentState?.showSnackBar(SnackBar(
      backgroundColor: r.failed > 0 ? AppConstants.alertRed : AppConstants.deepEmerald,
      content: Text([
        if (r.sent > 0) 'Offline records sent: ${r.sent} (آف لائن ریکارڈ بھیج دیے گئے)',
        if (r.failed > 0) 'Refused by the server: ${r.failed}. See Data Sync Status. (سرور نے قبول نہیں کیا)',
      ].join('\n')),
    ));
  }
}
