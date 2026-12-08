import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:smart_khata_app/core/constants.dart';
import 'package:smart_khata_app/screens/reports_screen.dart';

const _json = {'content-type': 'application/json'};

final _ledger = {
  'entries': [
    {
      'type': 'inflow',
      'category': 'khata_payment',
      'description': 'Customer Payment (Khata payment received)',
      'amount': 17000.0,
      'payment_method': 'cash',
      'date': '2026-12-05T10:00:00+00:00',
      'running_balance': 17000.0,
    },
    {
      'type': 'outflow',
      'category': 'utilities',
      'description': 'Electricity bill',
      'amount': 500.0,
      'payment_method': 'jazzcash',
      'date': '2026-12-07T20:30:00+00:00', // 01:30 on 8 Dec in Pakistan
      'running_balance': 16500.0,
    }
  ],
  'total_inflow': 17000.0,
  'total_outflow': 0.0,
  'running_balance': 17000.0,
  'wallet_balances': {'cash': 17000.0, 'jazzcash': 0.0, 'easypaisa': 0.0, 'nayapay': 0.0, 'bank': 0.0},
};

/// A stand-in server. By default it answers as the live one did on 8 Dec 2026: the cash book loads,
/// while the summary and the forecast fail with a server error.
MockClient _server({bool ledgerFails = false}) => MockClient((request) async {
      switch (request.url.path) {
        case '/api/cashbook/ledger':
          return ledgerFails ? http.Response('Internal Server Error', 500) : http.Response(jsonEncode(_ledger), 200, headers: _json);
        case '/api/reports/summary':
        case '/api/forecast':
          return http.Response('Internal Server Error', 500);
      }
      return http.Response('', 400); // font downloads and anything else
    });

Future<void> _open(WidgetTester tester, MockClient server) async {
  SharedPreferences.setMockInitialValues({AppConstants.userRoleKey: 'owner', AppConstants.tokenKey: 'test'});
  await http.runWithClient(() async {
    await tester.pumpWidget(const MaterialApp(home: ReportsScreen()));
    await tester.pumpAndSettle();
  }, () => server);
}

void main() {
  testWidgets('The cash book still shows the money when the summary and the forecast fail', (tester) async {
    await _open(tester, _server());
    await tester.tap(find.text('CASH BOOK'));
    await tester.pumpAndSettle();
    expect(find.text('Rs. 17000'), findsOneWidget); // the Cash wallet
    expect(find.text('Customer Payment (Khata payment received)'), findsOneWidget);
    expect(find.text('No cashbook entries found'), findsNothing);
  });

  testWidgets('A cash book entry shows its Pakistan date, not its UTC date', (tester) async {
    await _open(tester, _server());
    await tester.tap(find.text('CASH BOOK'));
    await tester.pumpAndSettle();
    expect(find.text('2026-12-08 • JAZZCASH'), findsOneWidget);
    expect(find.text('2026-12-07 • JAZZCASH'), findsNothing);
    expect(find.text('2026-12-05 • CASH'), findsOneWidget);
  });

  testWidgets('A tab that fails to load says so, with a way to try again', (tester) async {
    await _open(tester, _server());
    expect(find.textContaining('Could not load the summary'), findsOneWidget);
    expect(find.text('TRY AGAIN'), findsOneWidget);
    expect(find.text('No summary data available'), findsNothing);
  });

  testWidgets('A cash book that fails to load never shows Rs. 0 as if it were the balance', (tester) async {
    await _open(tester, _server(ledgerFails: true));
    await tester.tap(find.text('CASH BOOK'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Could not load the cash book'), findsOneWidget);
    expect(find.text('Rs. 0'), findsNothing);
    expect(find.text('No cashbook entries found'), findsNothing);
  });
}
