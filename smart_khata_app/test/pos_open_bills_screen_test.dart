import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:smart_khata_app/core/constants.dart';
import 'package:smart_khata_app/core/open_bills.dart';
import 'package:smart_khata_app/models/product.dart';
import 'package:smart_khata_app/screens/pos_screen.dart';

Product _p(String id, String name, double price) => Product(
    id: id,
    name: name,
    category: 'G',
    unit: 'kg',
    buyingPrice: price * 0.8,
    sellingPrice: price,
    currentStock: 50,
    lowStockThreshold: 5,
    updatedAt: '');

const _key = 'open_bills_Bismillah_akram';

String _saved() {
  final b = OpenBills();
  b.current
    ..cart.add(_p('rice', 'Basmati Rice', 340), 2)
    ..walkIn = 'Ali'
    ..discount = '30';
  b.startNew();
  b.current
    ..cart.add(_p('sugar', 'Sugar', 155), 3)
    ..walkIn = 'Ahmed';
  return b.encode();
}

Future<void> _open(WidgetTester t, {String? saved, String user = 'akram'}) async {
  t.view.physicalSize = const Size(1080, 2340);
  t.view.devicePixelRatio = 3;
  addTearDown(t.view.reset);
  SharedPreferences.setMockInitialValues({
    AppConstants.userRoleKey: 'owner',
    AppConstants.storeNameKey: 'Bismillah',
    AppConstants.userNameKey: user,
    if (saved != null) _key: saved,
  });
  await t.pumpWidget(MaterialApp(home: PosScreen(key: UniqueKey())));
  await t.pumpAndSettle();
}

String _text(WidgetTester t, String key) => t.widget<Text>(find.byKey(Key(key))).data!;

void main() {
  testWidgets('each tab shows its own bill, with its own discount', (t) async {
    await _open(t, saved: _saved());
    expect(find.text('Ali • Rs. 650'), findsOneWidget);
    expect(find.text('Ahmed • Rs. 465'), findsOneWidget);
    expect(_text(t, 'cart_total'), 'Rs. 465');
    expect(find.byKey(const Key('cart_discount')), findsNothing);
    await t.ensureVisible(find.byKey(const Key('bill_1'))); // the test font is much wider than the real one
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('bill_1')));
    await t.pumpAndSettle();
    expect(_text(t, 'cart_total'), 'Rs. 650');
    expect(find.byKey(const Key('cart_line_rice')), findsOneWidget);
    expect(find.byKey(const Key('cart_line_sugar')), findsNothing);
    expect(find.text('after Rs. 30 discount'), findsOneWidget);
  });

  testWidgets('a new bill starts empty; an empty one is not doubled', (t) async {
    await _open(t, saved: _saved());
    await t.tap(find.byKey(const Key('new_bill')));
    await t.pumpAndSettle();
    expect(find.byKey(const Key('bill_3')), findsOneWidget);
    expect(_text(t, 'cart_total'), 'Rs. 0');
    await t.tap(find.byKey(const Key('new_bill')));
    await t.pump();
    expect(find.byKey(const Key('bill_4')), findsNothing);
    expect(find.textContaining('still empty'), findsOneWidget);
  });

  testWidgets('a change on one bill is kept on the phone and leaves the other alone', (t) async {
    await _open(t, saved: _saved());
    await t.tap(find.byKey(const Key('cart_plus_sugar')));
    await t.pumpAndSettle();
    final kept = OpenBills()..restore((await SharedPreferences.getInstance()).getString(_key));
    expect([for (final b in kept.all) b.cart.summary()], ['2 kg Basmati Rice', '4 kg Sugar']);
  });

  testWidgets('cancelling a bill asks first and removes only that one', (t) async {
    await _open(t, saved: _saved());
    await t.tap(find.byKey(const Key('cart_clear')));
    await t.pumpAndSettle();
    expect(find.textContaining('Cancel the bill for Ahmed?'), findsOneWidget);
    await t.tap(find.text('Clear'));
    await t.pumpAndSettle();
    expect(find.byKey(const Key('bill_2')), findsNothing);
    expect(_text(t, 'cart_total'), 'Rs. 650');
  });

  testWidgets('another user on the same phone does not see the bills', (t) async {
    await _open(t, saved: _saved(), user: 'waqas');
    expect(find.byKey(const Key('bill_2')), findsNothing);
    expect(_text(t, 'cart_total'), 'Rs. 0');
  });

  testWidgets('checkout shows only the selected bill', (t) async {
    await _open(t, saved: _saved());
    await t.tap(find.byKey(const Key('cart_checkout')));
    await t.pumpAndSettle();
    expect(_text(t, 'checkout_total'), 'Rs. 465');
    expect(find.textContaining('Ahmed (walk-in): 3 kg Sugar'), findsOneWidget);
  });

  group('Paying one of two bills', () {
    /// Confirms the bill on the screen against a stand-in server that answers POST /orders with [answer].
    Future<List<Map<String, dynamic>>> pay(WidgetTester t, http.Response Function(Map<String, dynamic>) answer) async {
      final posted = <Map<String, dynamic>>[];
      final server = MockClient((q) async {
        if (q.method == 'POST' && q.url.path.contains('/orders')) {
          posted.add(jsonDecode(q.body) as Map<String, dynamic>);
          return answer(posted.last);
        }
        return http.Response('{}', q.url.path.startsWith('/api/') ? 404 : 400);
      });
      await http.runWithClient(() async {
        await _open(t, saved: _saved());
        await t.tap(find.byKey(const Key('cart_checkout')));
        await t.pumpAndSettle();
        await t.ensureVisible(find.byKey(const Key('confirm_sale')));
        await t.tap(find.byKey(const Key('confirm_sale')));
        await t.pumpAndSettle();
      }, () => server);
      return posted;
    }

    testWidgets('one order is sent, for that bill only, and the waiting bill is shown next', (t) async {
      final before = OpenBills()..restore(_saved());
      expect(before.length, 2);
      final posted = await pay(t, (o) => http.Response(jsonEncode({...o, 'id': 'o1', 'invoice_no': 7}), 200));
      expect(posted.length, 1);
      expect([for (final l in posted.single['line_items'] as List) l['product_id']], ['sugar']);
      expect(posted.single['customer_name'], 'Ahmed');
      expect(posted.single['discount'], 0);
      expect(find.text('Next bill: Ali (اگلا بل)'), findsOneWidget);
      await t.tap(find.text('Next bill: Ali (اگلا بل)'));
      await t.pumpAndSettle();
      expect(find.byKey(const Key('bill_2')), findsNothing);
      expect(_text(t, 'cart_total'), 'Rs. 650');
      final kept = OpenBills()..restore((await SharedPreferences.getInstance()).getString(_key));
      expect(kept.all.single.label, 'Ali'); // the paid bill cannot come back
    });

    testWidgets('a sale the server refuses stays open, with the other bill', (t) async {
      await pay(t, (_) => http.Response(jsonEncode({'detail': 'Insufficient stock'}), 400));
      expect(find.textContaining('Insufficient stock'), findsOneWidget);
      expect(find.byKey(const Key('bill_1')), findsOneWidget);
      expect(find.byKey(const Key('bill_2')), findsOneWidget);
      expect(_text(t, 'cart_total'), 'Rs. 465');
    });
  });
}
