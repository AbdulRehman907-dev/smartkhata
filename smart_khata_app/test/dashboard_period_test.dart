import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:smart_khata_app/core/constants.dart';
import 'package:smart_khata_app/screens/dashboard_screen.dart';

const _json = {'content-type': 'application/json'};

/// A stand-in server: two recent orders in the order list, but 2,357 orders in the period report.
MockClient _server(List<String> asked) => MockClient((request) async {
      final path = request.url.path;
      asked.add(request.url.toString());
      if (path == '/api/reports/summary') {
        return http.Response(
            jsonEncode({
              'start_date': request.url.queryParameters['start_date'], 'end_date': request.url.queryParameters['end_date'],
              'total_revenue': 1234567.0, 'cost_of_goods_sold': 1000000.0, 'gross_profit': 234567.0,
              'total_expenses': 0.0, 'net_profit': 234567.0, 'total_returns': 0.0, 'wallet_balances': {},
              'order_count': 2357, 'paid_at_sale': 987654.0,
            }),
            200,
            headers: _json);
      }
      if (path == '/api/reports/dashboard') {
        return http.Response(
            jsonEncode({'today_revenue': 0.0, 'today_profit': 0.0, 'order_count': 0, 'cash_collected': 0.0}), 200,
            headers: _json);
      }
      if (path == '/api/orders' || path == '/api/orders/') {
        final order = {'id': 'o1', 'total_amount': 100.0, 'amount_paid_now': 100.0, 'payment_method': 'cash',
          'created_at': DateTime.now().toUtc().toIso8601String(), 'line_items': []};
        return http.Response(jsonEncode([order, {...order, 'id': 'o2'}]), 200, headers: _json);
      }
      if (path.startsWith('/api/')) return http.Response('[]', 200, headers: _json);
      return http.Response('{}', 404, headers: _json);
    });

Future<void> _frames(WidgetTester tester) async {
  for (var i = 0; i < 10; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

void main() {
  // 13 Dec 2026: a demo store with about 100 orders a week showed one week as "All Time", because the cards added
  // up the latest 100 orders the order list returns. They now show the server's totals for the period.
  testWidgets('All Time shows every order from the server, not the latest 100', (tester) async {
    // Wide, because the test font is far wider than the real one
    tester.view.physicalSize = const Size(2400, 3200);
    tester.view.devicePixelRatio = 2;
    addTearDown(tester.view.reset);
    SharedPreferences.setMockInitialValues({AppConstants.userRoleKey: 'owner', AppConstants.tokenKey: 'test'});
    final asked = <String>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(const MaterialApp(home: DashboardScreen()));
      await _frames(tester);
      await tester.tap(find.byType(PopupMenuButton<String>).first);
      await _frames(tester);
      await tester.tap(find.text('All Time (مکمل کھاتہ)'));
      await _frames(tester);
    }, () => _server(asked));

    expect(find.textContaining("All Time's"), findsWidgets);
    expect(asked.any((u) => u.contains('/api/reports/summary?start_date=2000-01-01')), isTrue, reason: '$asked');
    expect(find.text('2357'), findsOneWidget);
    expect(find.text('PKR 1,234,567'), findsWidgets);
    expect(find.text('PKR 987,654'), findsOneWidget); // Cash: paid at sale in the period
  });
}
