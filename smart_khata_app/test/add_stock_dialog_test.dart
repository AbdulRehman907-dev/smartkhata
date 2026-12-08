import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:smart_khata_app/core/constants.dart';
import 'package:smart_khata_app/core/stock_math.dart';
import 'package:smart_khata_app/screens/inventory_screen.dart';

const _json = {'content-type': 'application/json'};

final _rice = {
  'id': 'p1',
  'name': 'Basmati Rice',
  'urdu_name': '',
  'category': 'Grocery',
  'unit': 'kg',
  'buying_price': 80.0,
  'selling_price': 100.0,
  'current_stock': 10.0,
  'low_stock_threshold': 5.0,
  'supplier_id': null,
  'barcode': null,
  'updated_at': '2026-12-07T10:00:00+00:00',
};

/// A stand-in server with one product (10 kg bought at Rs. 80, sold at Rs. 100). Every body posted to
/// adjust-stock is kept in [posted].
MockClient _server(List<Map<String, dynamic>> posted) => MockClient((request) async {
      final path = request.url.path;
      if (path == '/api/products/adjust-stock') {
        posted.add(jsonDecode(request.body) as Map<String, dynamic>);
        return http.Response(jsonEncode(_rice), 200, headers: _json);
      }
      if (path == '/api/products') return http.Response(jsonEncode([_rice]), 200, headers: _json);
      if (path.startsWith('/api/')) return http.Response('[]', 200, headers: _json);
      return http.Response('', 400); // font downloads
    });

/// Opens Inventory → Basmati Rice → Adjust Stock and runs [steps] in the dialog, with the stand-in server answering.
/// [opening] runs just before the dialog opens.
Future<void> _inDialog(WidgetTester tester, List<Map<String, dynamic>> posted, Future<void> Function() steps,
    {void Function()? opening}) async {
  SharedPreferences.setMockInitialValues({AppConstants.userRoleKey: 'owner', AppConstants.tokenKey: 'test'});
  await http.runWithClient(() async {
    await tester.pumpWidget(const MaterialApp(home: InventoryScreen()));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Basmati Rice'));
    await tester.pumpAndSettle();
    opening?.call();
    await tester.tap(find.text('Adjust Stock / مال میں کمی بیشی'));
    await tester.pumpAndSettle();
    await steps();
  }, () => _server(posted));
}

Finder _box(String label) => find.widgetWithText(TextField, label);
const _qty = 'Quantity to Add (kg)';
const _buying = 'Buying price per kg (Rs.)';

Future<void> _save(WidgetTester tester) async {
  await tester.tap(find.text('SAVE ADJUSTMENT'));
  await tester.pumpAndSettle();
}

void main() {
  test('averageBuyingPrice follows the server rule', () {
    expect(averageBuyingPrice(oldStock: 10, oldPrice: 80, addedQty: 50, newPrice: 100), 96.67); // 5800 / 60
    expect(averageBuyingPrice(oldStock: 0, oldPrice: 80, addedQty: 10, newPrice: 90), 90);
    expect(averageBuyingPrice(oldStock: 10, oldPrice: 0, addedQty: 10, newPrice: 90), 90);
    expect(averageBuyingPrice(oldStock: -3, oldPrice: 80, addedQty: 10, newPrice: 90), 90);
  });

  testWidgets('Add Stock shows the new average and sends both prices and the wallet', (tester) async {
    final posted = <Map<String, dynamic>>[];
    await _inDialog(tester, posted, () async {
      await tester.enterText(_box(_qty), '50');
      await tester.enterText(_box(_buying), '100');
      await tester.pump();
      expect(find.textContaining('Rs. 96.67'), findsOneWidget);
      expect(find.textContaining('Profit per kg: Rs. 3.33'), findsOneWidget);
      await _save(tester);
    });
    expect(posted, [
      {
        'product_id': 'p1',
        'quantity_change': 50,
        'reason': 'purchase_restock',
        'buying_price': 100,
        'selling_price': 100,
        'paid_from': 'cash',
      }
    ]);
  });

  testWidgets('Paid from sits right under the quantity, where it stays in view while typing', (tester) async {
    await _inDialog(tester, <Map<String, dynamic>>[], () async {
      final qty = tester.getTopLeft(_box(_qty)).dy;
      final paidFrom = tester.getTopLeft(find.text('Paid from')).dy;
      expect(paidFrom, greaterThan(qty));
      expect(paidFrom, lessThan(tester.getTopLeft(_box(_buying)).dy));
    });
  });

  testWidgets('Saving says how much was paid and from which wallet', (tester) async {
    await _inDialog(tester, <Map<String, dynamic>>[], () async {
      await tester.enterText(_box(_qty), '50');
      await tester.enterText(_box(_buying), '100');
      await tester.pump();
      await _save(tester);
      expect(find.textContaining('Rs. 5000 paid from Cash'), findsOneWidget);
    });
  });

  testWidgets('Not paid yet sends no wallet', (tester) async {
    final posted = <Map<String, dynamic>>[];
    await _inDialog(tester, posted, () async {
      await tester.enterText(_box(_qty), '5');
      await tester.ensureVisible(find.text('Cash'));
      await tester.tap(find.text('Cash'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Not paid yet').last);
      await tester.pumpAndSettle();
      await _save(tester);
    });
    expect(posted.single['paid_from'], isNull);
    expect(posted.single['buying_price'], 80); // the box still holds the current price
    expect(find.textContaining('paid from'), findsNothing);
  });

  testWidgets('An emptied buying price is not sent', (tester) async {
    final posted = <Map<String, dynamic>>[];
    await _inDialog(tester, posted, () async {
      await tester.enterText(_box(_qty), '5');
      await tester.enterText(_box(_buying), '');
      await _save(tester);
    });
    expect(posted.single.containsKey('buying_price'), isFalse);
    expect(posted.single['paid_from'], 'cash');
  });

  for (final typed in ['abc', '1,200']) {
    testWidgets('A price that is not a number ("$typed") is not sent', (tester) async {
      final posted = <Map<String, dynamic>>[];
      await _inDialog(tester, posted, () async {
        await tester.enterText(_box(_qty), '5');
        await tester.enterText(_box(_buying), typed);
        await tester.pump();
        await _save(tester);
        expect(tester.widget<TextField>(_box(_buying)).decoration?.errorText, isNotNull);
        expect(find.text('SAVE ADJUSTMENT'), findsOneWidget); // the dialog stays open
      });
      expect(posted, isEmpty);
    });
  }

  testWidgets('The options sheet and the Add Stock dialog fit a small phone', (tester) async {
    _smallPhone(tester); // any overflow fails the test
    final posted = <Map<String, dynamic>>[];
    await _inDialog(tester, posted, () async {
      await tester.enterText(_box(_qty), '50');
      await tester.enterText(_box(_buying), '100');
      await tester.pump();
      await tester.ensureVisible(find.textContaining('Bought from one of your suppliers'));
      await tester.pumpAndSettle();
      await _save(tester);
    });
    expect(posted.single['buying_price'], 100);
  });

  for (final close in ['CANCEL', 'SAVE ADJUSTMENT']) {
    testWidgets('Closing the dialog with $close frees its text boxes', (tester) async {
      final open = <Object>{}; // text boxes made since the dialog opened and not freed yet
      void track(ObjectEvent event) {
        if (event.object is! TextEditingController) return;
        if (event is ObjectCreated) open.add(event.object);
        if (event is ObjectDisposed) open.remove(event.object);
      }

      addTearDown(() => FlutterMemoryAllocations.instance.removeListener(track));
      await _inDialog(tester, <Map<String, dynamic>>[], () async {
        expect(open, hasLength(3)); // quantity, buying price, selling price
        await tester.enterText(_box(_qty), '5');
        await tester.tap(find.text(close));
        await tester.pumpAndSettle();
        expect(find.text('SAVE ADJUSTMENT'), findsNothing); // closed
      }, opening: () => FlutterMemoryAllocations.instance.addListener(track));
      expect(open, isEmpty);
    });
  }

  testWidgets('Both choices show their whole label on a 375 px phone', (tester) async {
    tester.view.physicalSize = const Size(750, 1624); // 375 x 812
    tester.view.devicePixelRatio = 2.0;
    addTearDown(tester.view.reset);
    await _inDialog(tester, <Map<String, dynamic>>[], () async {
      for (final label in ['➕ Add Stock', '➖ Deduct / Wastage']) {
        final text = tester.renderObject<RenderParagraph>(find.text(label));
        expect(text.size.width, greaterThanOrEqualTo(text.getMaxIntrinsicWidth(double.infinity) - 0.5),
            reason: '"$label" is cut short');
      }
      await tester.tap(find.text('➖ Deduct / Wastage'));
      await tester.pumpAndSettle();
      expect(_box('Quantity to Deduct (kg)'), findsOneWidget);
    });
  });

  testWidgets('Deduct shows no price boxes', (tester) async {
    final posted = <Map<String, dynamic>>[];
    await _inDialog(tester, posted, () async {
      await tester.tap(find.text('➖ Deduct / Wastage'));
      await tester.pumpAndSettle();
      expect(find.textContaining('Buying price'), findsNothing);
      expect(find.text('Cash'), findsNothing);
      await tester.enterText(_box('Quantity to Deduct (kg)'), '2');
      await _save(tester);
    });
    expect(posted, [
      {'product_id': 'p1', 'quantity_change': -2, 'reason': 'wastage_correction'}
    ]);
  });
}

void _smallPhone(WidgetTester tester) {
  tester.view.physicalSize = const Size(720, 1280); // 360 x 640, a small Android phone
  tester.view.devicePixelRatio = 2.0;
  addTearDown(tester.view.reset);
}
