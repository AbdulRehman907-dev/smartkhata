import 'dart:async';
import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:smart_khata_app/core/auto_sync.dart';
import 'package:smart_khata_app/core/constants.dart';
import 'package:smart_khata_app/core/shop_id.dart';
import 'package:smart_khata_app/core/sync_manager.dart';

String _token(Map<String, dynamic> body) =>
    'h.${base64Url.encode(utf8.encode(jsonEncode(body))).replaceAll('=', '')}.s';

void main() {
  late bool login, pending, online, broken;
  late int pushes;
  late DateTime clock;
  late List<SyncResult> told;
  late AutoSync sync;

  setUp(() {
    login = pending = online = true;
    broken = false;
    pushes = 0;
    clock = DateTime(2026, 12, 23, 10);
    told = [];
    sync = AutoSync(
      signedIn: () async => login,
      hasPending: () async => pending,
      reachable: () async => online,
      push: () async {
        pushes++;
        if (broken) throw Exception('server error');
        pending = false;
        return const SyncResult(orders: 1);
      },
      onSent: told.add,
      now: () => clock,
    );
  });

  test('a waiting sale is sent once and the user is told', () async {
    await sync.check();
    await sync.check();
    expect(pushes, 1);
    expect(told.single.sent, 1);
  });

  test('nothing is sent without internet, and the sale goes as soon as it returns', () async {
    online = false;
    for (var i = 0; i < 5; i++) {
      await sync.check();
    }
    expect(pushes, 0);
    online = true;
    await sync.check();
    expect(pushes, 1);
  });

  test('nothing is sent when logged out or when nothing waits', () async {
    login = false;
    await sync.check();
    login = true;
    pending = false;
    await sync.check();
    expect(pushes, 0);
  });

  test('after a failed send the wait doubles from 30 seconds to 15 minutes', () async {
    broken = true;
    await sync.check();
    for (final wait in [30, 60, 120, 240, 480, 900, 900]) {
      final before = pushes;
      clock = clock.add(Duration(seconds: wait - 1));
      await sync.check();
      expect(pushes, before, reason: 'too early after $wait s');
      clock = clock.add(const Duration(seconds: 1));
      await sync.check();
      expect(pushes, before + 1, reason: 'due after $wait s');
    }
    expect(told, isEmpty);
  });

  test('a long wait ends when the connection drops and returns, or the app is reopened', () async {
    broken = true;
    await sync.check();
    online = false;
    await sync.check();
    online = true;
    await sync.check();
    expect(pushes, 2);
    broken = false;
    await sync.check(fresh: true);
    expect(pushes, 3);
    expect(told, hasLength(1));
  });

  test('two looks at the same time send once', () async {
    final gate = Completer<bool>();
    final s = AutoSync(
      signedIn: () => gate.future,
      hasPending: () async => pending,
      reachable: () async => true,
      push: () async {
        pushes++;
        return const SyncResult(orders: 1);
      },
      onSent: told.add,
    );
    final both = Future.wait([s.check(), s.check()]);
    gate.complete(true);
    await both;
    expect(pushes, 1);
  });

  test('the shop is read from the login, kept when the login expires, and gone after logout', () async {
    SharedPreferences.setMockInitialValues({
      AppConstants.tokenKey: _token({'sub': 'u', 'shop_id': 'shop-ا-1'})
    });
    expect(await currentShopId(), 'shop-ا-1');
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(AppConstants.tokenKey);
    expect(await currentShopId(), 'shop-ا-1');
    await prefs.clear();
    expect(await currentShopId(), isNull);
    expect(shopIdOf('not a token'), isNull);
    expect(shopIdOf(_token({'sub': 'u'})), isNull);
  });
}
