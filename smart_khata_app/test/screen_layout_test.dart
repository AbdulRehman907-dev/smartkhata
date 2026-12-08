import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:smart_khata_app/core/constants.dart';
import 'package:smart_khata_app/screens/inventory_screen.dart';
import 'package:smart_khata_app/screens/khata_screen.dart';
import 'package:smart_khata_app/screens/pos_screen.dart';

/// A stand-in server: every API list is empty. Anything else (font downloads) is refused, as in a normal test run.
final _emptyShop = MockClient((request) async => request.url.path.startsWith('/api/')
    ? http.Response('[]', 200, headers: {'content-type': 'application/json'})
    : http.Response('', 400));

Future<void> _open(WidgetTester tester, Widget screen) async {
  SharedPreferences.setMockInitialValues({AppConstants.userRoleKey: 'owner', AppConstants.tokenKey: 'test'});
  await http.runWithClient(() async {
    await tester.pumpWidget(MaterialApp(home: screen));
    await tester.pumpAndSettle();
  }, () => _emptyShop);
}

Finder _inTopBar(Finder f) => find.descendant(of: find.byType(AppBar), matching: f);

void main() {
  testWidgets('Customers has one add-customer button, the round one at the bottom', (tester) async {
    await _open(tester, const KhataScreen());
    expect(_inTopBar(find.byIcon(Icons.person_add_alt_1)), findsNothing);
    expect(find.byType(FloatingActionButton), findsOneWidget);
  });

  testWidgets('Inventory has one add-product button, the round one at the bottom', (tester) async {
    await _open(tester, const InventoryScreen());
    expect(_inTopBar(find.byIcon(Icons.add)), findsNothing);
    expect(find.byType(FloatingActionButton), findsOneWidget);
  });

  testWidgets('POS search shows no barcode icon and does not offer barcode scanning', (tester) async {
    await _open(tester, const PosScreen());
    expect(find.byIcon(Icons.qr_code_scanner), findsNothing);
    expect(find.textContaining('barcode'), findsNothing);
  });
}
