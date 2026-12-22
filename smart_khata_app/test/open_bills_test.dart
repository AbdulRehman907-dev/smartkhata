import 'package:flutter_test/flutter_test.dart';
import 'package:smart_khata_app/core/open_bills.dart';
import 'package:smart_khata_app/core/pos_cart.dart';
import 'package:smart_khata_app/models/customer.dart';
import 'package:smart_khata_app/models/product.dart';

Product _p(String id, String name, double price, double stock) => Product(
    id: id, name: name, category: 'G', unit: 'kg', buyingPrice: price * 0.8, sellingPrice: price, currentStock: stock,
    lowStockThreshold: 5, updatedAt: '');

final rice = _p('rice', 'Basmati Rice', 300, 80);
final sugar = _p('sugar', 'Sugar', 150, 4);
Customer _ali([double due = 800]) =>
    Customer(id: 'ali', name: 'Ali Raza', phone: '0321', address: '', type: 'regular', balanceDue: due, creditLimit: 5000,
        updatedAt: '');

/// Ali (rice, credit, on hold) and Ahmed (walk-in, sugar, on the screen).
OpenBills _two() {
  final b = OpenBills();
  b.current
    ..cart.add(rice, 2)
    ..customer = _ali()
    ..mode = PayMode.credit
    ..discount = '50';
  expect(b.startNew(), isNull);
  b.current
    ..cart.add(sugar, 3)
    ..walkIn = 'Ahmed';
  return b;
}

void main() {
  test('each bill keeps its own items, customer, discount and payment', () {
    final b = _two();
    expect(b.length, 2);
    expect(b.waiting, 1);
    expect(b.current.label, 'Ahmed');
    expect(b.current.total, 450);
    expect(b.current.mode, PayMode.full);
    b.switchTo(b.all.first);
    expect(b.current.label, 'Ali Raza');
    expect(b.current.total, 550);
    expect(b.current.cart.summary(), '2 kg Basmati Rice');
    expect(b.current.mode, PayMode.credit);
  });

  test('paying one bill leaves the other open and untouched', () {
    final b = _two();
    final ali = b.all.first;
    b.close(b.current);
    expect(b.length, 1);
    expect(b.current, ali);
    expect(b.current.cart.qtyOf('rice'), 2);
    b.close(ali);
    expect(b.length, 1); // a new, empty bill is ready
    expect(b.current.isBlank, isTrue);
    expect(b.current.clientId, isNot(ali.clientId));
  });

  test('closing a waiting bill does not move the screen off the current one', () {
    final b = _two();
    final now = b.current;
    b.close(b.all.first);
    expect(b.current, now);
  });

  test('an empty bill is reused, and dropped when left', () {
    final b = OpenBills();
    expect(b.startNew(), contains('still empty'));
    b.current.cart.add(rice, 1);
    b.startNew();
    b.switchTo(b.all.first);
    expect(b.length, 1);
  });

  test('free bill numbers are used again and the number of bills is limited', () {
    final b = OpenBills();
    for (var i = 1; i < maxOpenBills; i++) {
      b.current.cart.add(rice, 1);
      expect(b.startNew(), isNull);
    }
    b.current.cart.add(rice, 1);
    expect(b.startNew(), contains('$maxOpenBills bills'));
    b.close(b.all[2]);
    expect(b.startNew(), isNull);
    expect(b.current.label, 'Bill 3');
    expect({for (final x in b.all) x.clientId}.length, b.length);
  });

  test('two bills wanting the last sugar: a note, and the second is stopped after the first is paid', () {
    final b = OpenBills();
    b.current.cart.add(sugar, 3);
    expect(b.sharedStockNote(sugar), isNull);
    b.startNew();
    b.current.cart.add(sugar, 3);
    expect(b.sharedStockNote(sugar), contains('2 open bills need 6 kg of Sugar; stock is 4'));
    b.close(b.current); // paid: 3 kg gone
    b.refresh(products: [rice, _p('sugar', 'Sugar', 160, 1)]);
    expect(checkoutProblem(cart: b.current.cart, mode: PayMode.full), contains('Only 1 kg of Sugar'));
    expect(b.current.total, 480); // and the new price
  });

  test('a customer on two bills: the second sees the balance after the first', () {
    final b = _two();
    b.refresh(customers: [_ali(1350)]);
    expect(b.all.first.customer!.balanceDue, 1350);
    b.refresh(); // nothing loaded: nothing lost
    expect(b.all.first.cart.length, 1);
  });

  test('open bills come back after the app is closed, with the same sale id', () {
    final b = _two();
    final ids = [for (final x in b.all) x.clientId];
    final again = OpenBills()..restore(b.encode());
    expect([for (final x in again.all) x.clientId], ids);
    expect(again.current.label, 'Ahmed');
    again.switchTo(again.all.first);
    expect(again.current.label, 'Ali Raza');
    expect(again.current.total, 550);
    expect(again.current.mode, PayMode.credit);
    expect(again.current.customer!.creditLimit, 5000);
  });

  test('blank bills are not kept, and a damaged or missing copy is ignored', () {
    final empty = OpenBills();
    final b = OpenBills()..restore(empty.encode());
    for (final bad in [null, '', '{', '[]', '{"bills":[{"number":1}]}']) {
      b.restore(bad);
    }
    expect(b.length, 1);
    expect(b.current.isBlank, isTrue);
  });

  test('a bill started before the kept ones are read stays open too', () {
    final late = OpenBills();
    late.current.cart.add(sugar, 1);
    late.restore(_two().encode());
    expect(late.length, 3);
    expect(late.current.cart.summary(), '1 kg Sugar');
  });
}
