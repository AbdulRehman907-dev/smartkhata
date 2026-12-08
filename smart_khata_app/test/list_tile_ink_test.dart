import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:smart_khata_app/core/constants.dart';
import 'package:smart_khata_app/screens/inventory_screen.dart';
import 'package:smart_khata_app/screens/khata_screen.dart';

/// A tap on a list row shows its ripple. A row painted inside a coloured box (a Container with a colour) hides
/// the ripple, because a ListTile draws it on the nearest Material behind that box. Newer Flutter versions fail
/// such a row in debug mode ("ListTile background color or ink splashes may be invisible"), as CI did on 8 Dec 2026.

const _json = {'content-type': 'application/json'};
final _rice = {
  'id': 'p1', 'name': 'Basmati Rice', 'urdu_name': '', 'category': 'Grocery', 'unit': 'kg', 'buying_price': 80.0,
  'selling_price': 100.0, 'current_stock': 10.0, 'low_stock_threshold': 5.0, 'supplier_id': null, 'barcode': null,
  'updated_at': '2026-12-07T10:00:00+00:00',
};
final _ali = {
  'id': 'c1', 'name': 'Ali', 'phone': '03001234567', 'address': '', 'type': 'regular', 'balance_due': 500.0,
  'credit_limit': 0.0, 'updated_at': '2026-12-07T10:00:00+00:00',
};

final _shop = MockClient((request) async {
  final path = request.url.path;
  if (path == '/api/products') return http.Response(jsonEncode([_rice]), 200, headers: _json);
  if (path == '/api/customers') return http.Response(jsonEncode([_ali]), 200, headers: _json);
  if (path.startsWith('/api/')) return http.Response('[]', 200, headers: _json);
  return http.Response('', 400); // font downloads are refused, as in a normal test run
});

Future<void> _open(WidgetTester tester, Widget screen) async {
  SharedPreferences.setMockInitialValues({AppConstants.userRoleKey: 'owner', AppConstants.tokenKey: 'test'});
  await http.runWithClient(() async {
    await tester.pumpWidget(MaterialApp(home: screen));
    await tester.pumpAndSettle();
  }, () => _shop);
}

/// Every tappable ListTile on screen reaches a Material before any box painted with a colour.
void _expectRipplesVisible(WidgetTester tester) {
  final tiles = tester.widgetList<ListTile>(find.byType(ListTile)).where((t) => t.onTap != null).toList();
  expect(tiles, isNotEmpty, reason: 'the screen should show a row to tap');
  for (final element in find.byType(ListTile).evaluate()) {
    if ((element.widget as ListTile).onTap == null) continue;
    String? hiddenBy;
    element.visitAncestorElements((ancestor) {
      final w = ancestor.widget;
      if (w is Material) return false;
      if (w is DecoratedBox && w.decoration is BoxDecoration && (w.decoration as BoxDecoration).color != null) {
        hiddenBy = '$w';
        return false;
      }
      return true;
    });
    expect(hiddenBy, isNull, reason: 'a coloured box hides the ripple of ${element.widget}');
  }
}

void main() {
  testWidgets('Inventory rows show their tap ripple', (tester) async {
    await _open(tester, const InventoryScreen());
    expect(find.text('Basmati Rice'), findsWidgets);
    _expectRipplesVisible(tester);
  });

  testWidgets('Customer rows show their tap ripple', (tester) async {
    await _open(tester, const KhataScreen());
    expect(find.text('Ali'), findsWidgets);
    _expectRipplesVisible(tester);
  });
}
