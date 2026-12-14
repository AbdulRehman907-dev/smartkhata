import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:smart_khata_app/core/update_manager.dart';

/// Font downloads are refused, as in a normal test run.
final _noNetwork = MockClient((_) async => http.Response('', 400));

void main() {
  testWidgets('On a narrow phone with large text the size badge stays inside the update dialog', (tester) async {
    tester.view.physicalSize = const Size(360, 780);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await http.runWithClient(() async {
      await tester.pumpWidget(MaterialApp(
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(textScaler: const TextScaler.linear(1.3)),
          child: child!,
        ),
        home: Builder(
          builder: (context) => TextButton(
            onPressed: () => AppUpdateManager.showUpdateDialog(
              context,
              serverVersion: '1.0.0',
              serverVersionCode: 8,
              downloadUrl: '/api/app/download',
              releaseNotesUr: 'نیا ورژن',
              releaseNotesEn: 'New update.',
              sizeMb: '57.6',
            ),
            child: const Text('open'),
          ),
        ),
      ));
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
    }, () => _noNetwork);

    expect(tester.takeException(), isNull);
    final dialog = tester.getRect(find.byType(AlertDialog));
    final badge = tester.getRect(find.text('57.6 MB'));
    expect(dialog.contains(badge.topLeft) && dialog.contains(badge.bottomRight), isTrue,
        reason: 'badge $badge is outside dialog $dialog');
  });
}
