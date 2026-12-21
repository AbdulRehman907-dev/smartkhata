import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_khata_app/core/pos_cart.dart';
import 'package:smart_khata_app/core/product_names.dart';
import 'package:smart_khata_app/models/customer.dart';
import 'package:smart_khata_app/models/product.dart';
import 'package:smart_khata_app/screens/pos_cart_panel.dart';

Product _p(String id, String name, double price, double stock, {String unit = 'kg'}) => Product(
      id: id,
      name: name,
      category: 'G',
      unit: unit,
      buyingPrice: price * 0.8,
      sellingPrice: price,
      currentStock: stock,
      lowStockThreshold: 5,
      updatedAt: '',
    );

final rice = _p('rice', 'Basmati Rice', 300, 80);
final sugar = _p('sugar', 'Sugar', 150, 100);
final oil = _p('oil', 'Cooking Oil', 550, 2, unit: 'litre');
final ali = Customer(id: 'ali', name: 'Ali Raza', phone: '03211234567', address: '', type: 'regular', balanceDue: 800, updatedAt: '');

void main() {
  group('One open cart, many items', () {
    test('items are added one after another to the same cart', () {
      final cart = PosCart();
      expect(cart.add(rice, 2), isNull); // "2 kg chawal daal do"
      expect(cart.add(sugar, 3), isNull); // "3 kg cheeni bhi"
      expect(cart.add(oil, 1), isNull);
      expect(cart.length, 3);
      expect(cart.subtotal, 2 * 300 + 3 * 150 + 550);
      expect(cart.summary(), '2 kg Basmati Rice, 3 kg Sugar, 1 litre Cooking Oil');
    });

    test('the same item again goes on its own line', () {
      final cart = PosCart()..add(sugar, 3);
      cart.add(sugar, 2.5);
      expect(cart.length, 1);
      expect(cart.qtyOf('sugar'), 5.5);
    });

    test('never more than the stock, and nothing changes when refused', () {
      final cart = PosCart()..add(oil, 2);
      expect(cart.add(oil, 1), 'Only 2 litre of Cooking Oil in stock');
      expect(cart.qtyOf('oil'), 2);
      expect(cart.add(rice, 0), isNotNull);
      expect(cart.qtyOf('rice'), 0);
    });
  });

  group('Edit and remove before checkout', () {
    test('a line is changed to the quantity said', () {
      final cart = PosCart()
        ..add(rice, 2)
        ..add(sugar, 3);
      expect(cart.setQuantity(sugar, 2), isNull); // "cheeni 2 kg kar do"
      expect(cart.qtyOf('sugar'), 2);
      expect(cart.setQuantity(sugar, 200), isNotNull); // more than the stock: refused
      expect(cart.qtyOf('sugar'), 2);
    });

    test('a line is removed, by the delete control, by zero or by - at one', () {
      final cart = PosCart()
        ..add(rice, 2)
        ..add(sugar, 1)
        ..add(oil, 1);
      cart.remove('rice'); // "rice hata do"
      expect(cart.lineFor('rice'), isNull);
      cart.decrement(sugar);
      expect(cart.lineFor('sugar'), isNull);
      cart.setQuantity(oil, 0);
      expect(cart.isEmpty, isTrue);
    });

    test('the cart the voice reader sends back keeps the order lines were added in', () {
      final cart = PosCart()
        ..add(rice, 2)
        ..add(sugar, 3);
      final ok = cart.replaceFrom([
        {'product_id': 'oil', 'quantity': 1},
        {'product_id': 'sugar', 'quantity': 2},
        {'product_id': 'rice', 'quantity': 2},
      ], [rice, sugar, oil]);
      expect(ok, isTrue);
      expect(cart.lines.map((l) => l.product.id).toList(), ['rice', 'sugar', 'oil']);
      expect(cart.qtyOf('sugar'), 2);
      expect(cart.replaceFrom([{'product_id': 'new', 'quantity': 1}], [rice]), isFalse); // product list needs a refresh
      expect(cart.toServerCart(), isEmpty);
    });
  });

  group('Walk-in (one-time) customer checkout', () {
    PosCart cart() => PosCart()
      ..add(rice, 2)
      ..add(sugar, 3);

    test('a walk-in pays in full: one order, a name, no customer record', () {
      final c = cart();
      expect(checkoutProblem(cart: c, mode: PayMode.full), isNull);
      final now = DateTime(2026, 12, 16, 10);
      final payload = buildOrderPayload(
          cart: c, mode: PayMode.full, wallet: 'jazzcash', clientId: 'order_1', now: now, walkIn: '  Ahmed   Khan ');
      expect(payload['customer_id'], isNull);
      expect(payload['customer_name'], 'Ahmed Khan');
      expect(payload['payment_method'], 'jazzcash');
      expect(payload['client_id'], 'order_1');
      expect(payload['total_amount'], 1050);
      expect(payload['amount_paid_now'], 1050);
      expect(payload['amount_added_to_khata'], 0);
      expect((payload['line_items'] as List).length, 2);
    });

    test('a walk-in with no name is shown as Walk-in Customer', () {
      final payload = buildOrderPayload(
          cart: cart(), mode: PayMode.full, wallet: 'cash', clientId: 'o', now: DateTime(2026), walkIn: '');
      expect(payload['customer_name'], walkInLabel);
      expect(walkInName('walk-in customer'), isNull);
    });

    test('credit or part payment for a walk-in is refused and says to add the customer', () {
      expect(checkoutProblem(cart: cart(), mode: PayMode.credit), walkInMustPayInFull);
      expect(checkoutProblem(cart: cart(), mode: PayMode.partial, paidNow: 100), walkInMustPayInFull);
      expect(walkInMustPayInFull, contains('add them as a customer'));
    });

    test('a known customer can take it on the khata or pay part of it', () {
      expect(checkoutProblem(cart: cart(), mode: PayMode.credit, customer: ali), isNull);
      expect(checkoutProblem(cart: cart(), mode: PayMode.partial, customer: ali, paidNow: 0), isNotNull);
      final p = buildOrderPayload(
          cart: cart(), mode: PayMode.partial, wallet: 'cash', clientId: 'o', now: DateTime(2026), customer: ali, paidNow: 400);
      expect(p['payment_method'], 'partial');
      expect(p['wallet'], 'cash');
      expect(p['customer_id'], 'ali');
      expect(p['amount_added_to_khata'], 650);
    });

    test('an empty cart cannot be checked out', () {
      expect(checkoutProblem(cart: PosCart(), mode: PayMode.full), isNotNull);
    });

    test('the whole cart is read back once', () {
      final text = readBack(cart: cart(), mode: PayMode.full, wallet: 'cash', walkIn: 'Ahmed');
      expect(text, 'Ahmed (walk-in): 2 kg Basmati Rice, 3 kg Sugar. Total Rs. 1050, CASH.');
    });

    test('only the Urdu part of a reply is spoken', () {
      expect(spokenPart('➕ 2 kg چاول کارٹ میں ڈال دیا۔ (Added 2 kg Rice. Total Rs. 600.)'), '2 kg چاول کارٹ میں ڈال دیا۔');
    });
  });

  group('Cart panel', () {
    Future<PosCart> pump(WidgetTester tester, {void Function()? onCheckout, void Function(CartLine)? onEdit}) async {
      final cart = PosCart()
        ..add(rice, 2)
        ..add(sugar, 3);
      await tester.pumpWidget(MaterialApp(
        home: Scaffold(
          body: StatefulBuilder(
            builder: (ctx, setState) => Align(
              alignment: Alignment.bottomCenter,
              child: PosCartPanel(
                cart: cart,
                onChanged: () => setState(() {}),
                onEditQuantity: onEdit ?? (_) {},
                onIncrement: (l) => setState(() => cart.add(l.product, 1)),
                onCheckout: onCheckout ?? () {},
                onClear: () => setState(cart.clear),
                customerLabel: 'Walk-in',
              ),
            ),
          ),
        ),
      ));
      return cart;
    }

    testWidgets('shows every line with quantity, unit, price, line total and the total', (tester) async {
      await pump(tester);
      expect(find.text('2 kg × Rs. 300 = Rs. 600'), findsOneWidget);
      expect(find.text('3 kg × Rs. 150 = Rs. 450'), findsOneWidget);
      expect(find.text('Rs. 1050'), findsOneWidget);
      expect(find.text('Cart (2) / کارٹ'), findsOneWidget);
    });

    testWidgets('+, - and delete change the cart and the total', (tester) async {
      final cart = await pump(tester);
      await tester.tap(find.byKey(const Key('cart_plus_sugar')));
      await tester.pump();
      expect(cart.qtyOf('sugar'), 4);
      await tester.tap(find.byKey(const Key('cart_minus_rice')));
      await tester.pump();
      expect(cart.qtyOf('rice'), 1);
      await tester.tap(find.byKey(const Key('cart_remove_rice')));
      await tester.pump();
      expect(cart.lineFor('rice'), isNull);
      expect(find.byKey(const Key('cart_line_rice')), findsNothing);
      expect(find.text('Rs. 600'), findsOneWidget); // 4 kg sugar
    });

    testWidgets('tapping the quantity opens the editor; Checkout is one tap', (tester) async {
      CartLine? edited;
      var checkedOut = false;
      await pump(tester, onEdit: (l) => edited = l, onCheckout: () => checkedOut = true);
      await tester.tap(find.byKey(const Key('cart_qty_sugar')));
      expect(edited?.product.id, 'sugar');
      await tester.tap(find.byKey(const Key('cart_checkout')));
      expect(checkedOut, isTrue);
    });
  });

  group('22 Dec 2026 fixes', () {
    test('every sale gets its own client_id, even in the same millisecond', () {
      final now = DateTime(2026, 12, 22, 10);
      final ids = {for (var i = 0; i < 200; i++) newClientId(now)};
      expect(ids.length, 200);
      expect(ids.first, startsWith('order_${now.millisecondsSinceEpoch}_'));
    });

    test('a discount lowers the total, the khata share and the read-back', () {
      final cart = PosCart()
        ..add(rice, 2)
        ..add(sugar, 3); // Rs. 1050
      final order = buildOrderPayload(
          cart: cart, mode: PayMode.credit, wallet: 'cash', clientId: 'c1', now: DateTime(2026), customer: ali, discount: 50);
      expect(order['subtotal'], 1050);
      expect(order['discount'], 50);
      expect(order['total_amount'], 1000);
      expect(order['amount_added_to_khata'], 1000);
      expect(readBack(cart: cart, mode: PayMode.full, wallet: 'cash', discount: 50), contains('Total Rs. 1000 (discount Rs. 50)'));
      expect(checkoutProblem(cart: cart, mode: PayMode.full, discount: 2000), contains('discount'));
    });

    test('credit limit: the owner may go past it, an employee may not', () {
      final limited = Customer(
          id: 'k', name: 'Kamran', phone: '', address: '', type: 'regular', balanceDue: 300, creditLimit: 1000, updatedAt: '');
      final cart = PosCart()..add(rice, 3); // Rs. 900 -> khata 1200
      expect(khataAmount(cart: cart, mode: PayMode.credit), 900);
      expect(khataAmount(cart: cart, mode: PayMode.partial, paidNow: 400), 500);
      expect(overCreditLimit(limited, 900), 1200);
      expect(overCreditLimit(limited, 500), isNull);
      expect(overCreditLimit(ali, 99999), isNull); // no limit set
      expect(checkoutProblem(cart: cart, mode: PayMode.credit, customer: limited, isOwner: true), isNull);
      expect(checkoutProblem(cart: cart, mode: PayMode.credit, customer: limited, isOwner: false), contains('Only the owner'));
      expect(checkoutProblem(cart: cart, mode: PayMode.partial, customer: limited, paidNow: 400, isOwner: false), isNull);
      expect(checkoutProblem(cart: cart, mode: PayMode.full, customer: limited, isOwner: false), isNull);
    });

    testWidgets('the cart panel shows the total after the discount', (tester) async {
      final cart = PosCart()..add(rice, 2); // Rs. 600
      await tester.pumpWidget(MaterialApp(
        home: Scaffold(
          body: PosCartPanel(
            cart: cart,
            onChanged: () {},
            onEditQuantity: (_) {},
            onIncrement: (_) {},
            onCheckout: () {},
            onClear: () {},
            customerLabel: 'Walk-in',
            discount: 100,
          ),
        ),
      ));
      expect(find.text('Rs. 500'), findsOneWidget);
      expect(find.byKey(const Key('cart_discount')), findsOneWidget);
    });
  });

  group('Other names for voice (22 Dec 2026)', () {
    test('typed names are split at commas, trimmed and kept once', () {
      expect(parseOtherNames(' chol, Kainat ، ٹوٹا چاول,, chol \n kainat'), ['chol', 'Kainat', 'ٹوٹا چاول']);
      expect(parseOtherNames(''), isEmpty);
      expect(parseOtherNames('a' * 50).single.length, 40);
      expect(formatOtherNames(['chol', 'kainat']), 'chol, kainat');
    });

    test('a product reads its other names from the server', () {
      final p = Product.fromJson({'id': 's', 'name': 'Sella Rice', 'aliases': ['chol', 'kainat']});
      expect(p.aliases, ['chol', 'kainat']);
      expect(Product.fromJson({'id': 'x', 'name': 'X'}).aliases, isEmpty);
      expect(p.toJson().containsKey('aliases'), isFalse); // the phone's table has no such column
    });
  });
}
