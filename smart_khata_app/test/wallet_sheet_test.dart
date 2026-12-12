import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_khata_app/screens/wallet_breakdown_sheet.dart';

void main() {
  // build 7 phone: the Cash card's sheet stopped half way up, and its View Cashbook button was cut off and
  // could not be tapped.
  testWidgets('the whole wallet sheet opens on a phone and its button works', (tester) async {
    tester.view.physicalSize = const Size(720, 1600);
    tester.view.devicePixelRatio = 2;
    tester.view.padding = const FakeViewPadding(top: 48, bottom: 48);
    addTearDown(tester.view.reset);

    var opened = 0;
    await tester.pumpWidget(MaterialApp(
      home: Builder(
        builder: (context) => Scaffold(
          body: Center(
            child: ElevatedButton(
              onPressed: () => showWalletBreakdownSheet(
                context,
                wallets: const {'cash': 20439.0, 'jazzcash': 0.0, 'easypaisa': 0.0, 'bank': 0.0, 'nayapay': 0.0},
                onViewCashbook: () => opened++,
              ),
              child: const Text('open'),
            ),
          ),
        ),
      ),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();

    final button = find.textContaining('View Cashbook');
    expect(button, findsOneWidget);
    // The test font is wider than the real one, so the sheet may need a scroll: the button must be reachable
    // and end up above the phone's gesture bar.
    await tester.ensureVisible(button);
    await tester.pumpAndSettle();
    expect(tester.getRect(button).bottom, lessThanOrEqualTo(800 - 48));
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(opened, 1);
    expect(find.textContaining('View Cashbook'), findsNothing); // the sheet closed
  });
}
