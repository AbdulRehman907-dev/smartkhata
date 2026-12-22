/// Several bills open at once on the New Sale screen, as at a mart's till: one customer goes back for something while
/// the next is served. Each bill has its own cart, customer, discount and payment. Nothing is saved on the server and
/// no stock moves until a bill is paid; paying one leaves the others as they are.
library;

import 'dart:convert';

import '../models/customer.dart';
import '../models/product.dart';
import 'pos_cart.dart';
import 'stock_rules.dart';

/// More than this many waiting bills is a mistake, not a queue.
const maxOpenBills = 10;

class OpenBill {
  final int number;

  /// The sale's client_id, fixed when the bill is opened: if the app closes just as the bill is being saved and the
  /// bill is sent again, the server sees the same sale and keeps one.
  final String clientId;
  final PosCart cart = PosCart();
  Customer? customer; // null: walk-in (one-time) customer
  String walkIn = '';
  String discount = '';
  String paidNow = '';
  PayMode mode = PayMode.full;
  String wallet = 'cash';

  OpenBill(this.number, this.clientId);

  /// Nothing on it yet: not worth keeping.
  bool get isBlank => cart.isEmpty && customer == null && walkInName(walkIn) == null;

  String get label => customer?.name ?? walkInName(walkIn) ?? 'Bill $number';

  double get total {
    final d = double.tryParse(discount.trim().replaceAll(',', '')) ?? 0.0;
    return (cart.subtotal - d).clamp(0.0, double.infinity).toDouble();
  }

  Map<String, dynamic> toJson() => {
        'number': number,
        'client_id': clientId,
        'lines': [
          for (final l in cart.lines) {'product': l.product.toJson(), 'quantity': l.quantity}
        ],
        'customer': customer == null ? null : {...customer!.toJson(), 'credit_limit': customer!.creditLimit},
        'walk_in': walkIn,
        'discount': discount,
        'paid_now': paidNow,
        'mode': mode.name,
        'wallet': wallet,
      };

  static OpenBill fromJson(Map<String, dynamic> j) {
    final b = OpenBill((j['number'] as num).toInt(), j['client_id'] as String);
    final lines = [for (final l in j['lines'] as List) Map<String, dynamic>.from(l as Map)];
    final products = [for (final l in lines) Product.fromJson(Map<String, dynamic>.from(l['product'] as Map))];
    b.cart.replaceFrom([
      for (var i = 0; i < lines.length; i++) {'product_id': products[i].id, 'quantity': lines[i]['quantity']}
    ], products);
    if (j['customer'] is Map) b.customer = Customer.fromJson(Map<String, dynamic>.from(j['customer'] as Map));
    b.walkIn = j['walk_in'] as String? ?? '';
    b.discount = j['discount'] as String? ?? '';
    b.paidNow = j['paid_now'] as String? ?? '';
    b.mode = PayMode.values.where((m) => m.name == j['mode']).firstOrNull ?? PayMode.full;
    b.wallet = posWallets.contains(j['wallet']) ? j['wallet'] as String : 'cash';
    return b;
  }
}

class OpenBills {
  final List<OpenBill> _bills = [];
  late OpenBill _current;

  OpenBills() {
    _current = _open();
  }

  List<OpenBill> get all => List.unmodifiable(_bills);
  OpenBill get current => _current;
  int get length => _bills.length;

  /// Bills other than the one on the screen that have something on them.
  int get waiting => _bills.where((b) => b != _current && !b.isBlank).length;

  OpenBill _open() {
    var n = 1;
    while (_bills.any((b) => b.number == n)) {
      n++;
    }
    final b = OpenBill(n, newClientId(DateTime.now()));
    _bills.add(b);
    return b;
  }

  /// Starts a bill for the next customer. Returns why it cannot, or null when done.
  String? startNew() {
    if (_current.isBlank) return 'This bill is still empty: use it for the next customer. / یہ بل ابھی خالی ہے۔';
    if (_bills.length >= maxOpenBills) return '$maxOpenBills bills are open. Finish or close one first.';
    _current = _open();
    return null;
  }

  /// Goes to another open bill; a blank bill left behind is dropped.
  void switchTo(OpenBill bill) {
    if (!_bills.contains(bill) || bill == _current) return;
    if (_current.isBlank) _bills.remove(_current);
    _current = bill;
  }

  /// Takes a paid or cancelled bill off. The one that has waited longest is next; with none left, a new bill opens.
  void close(OpenBill bill) {
    _bills.remove(bill);
    if (bill == _current) _current = _bills.firstOrNull ?? _open();
  }

  /// Every bill takes the new stock and prices, and its customer's new balance.
  void refresh({List<Product> products = const [], List<Customer> customers = const []}) {
    for (final b in _bills) {
      if (products.isNotEmpty) b.cart.replaceFrom(b.cart.toServerCart(), products);
      final c = b.customer;
      if (c != null) b.customer = customers.where((x) => x.id == c.id).firstOrNull ?? c;
    }
  }

  /// A note when the open bills together need more of [p] than there is; the first one paid gets it.
  String? sharedStockNote(Product p) {
    final holding = _bills.where((b) => b.cart.qtyOf(p.id) > 0).toList();
    final need = holding.fold(0.0, (s, b) => s + b.cart.qtyOf(p.id));
    if (holding.length < 2 || need <= p.currentStock + 1e-9) return null;
    return '${holding.length} open bills need ${formatQty(need)} ${p.unit} of ${p.name}; stock is '
        '${formatQty(p.currentStock)}. The first bill paid gets it.';
  }

  String encode() => jsonEncode({
        'current': _current.clientId,
        'bills': [
          for (final b in _bills)
            if (!b.isBlank) b.toJson()
        ],
      });

  /// Brings back the bills kept on the phone. Anything already started on this screen stays open too. A text that
  /// cannot be read is ignored.
  void restore(String? saved) {
    if (saved == null || saved.isEmpty) return;
    List<OpenBill> kept;
    String? currentId;
    try {
      final j = Map<String, dynamic>.from(jsonDecode(saved) as Map);
      currentId = j['current'] as String?;
      kept = [for (final b in j['bills'] as List) OpenBill.fromJson(Map<String, dynamic>.from(b as Map))];
    } catch (_) {
      return;
    }
    if (kept.isEmpty) return;
    final started = _current;
    _bills.clear();
    _bills.addAll(kept);
    if (started.isBlank) {
      _current = _bills.where((b) => b.clientId == currentId).firstOrNull ?? _bills.first;
    } else {
      _current = _open()
        ..customer = started.customer
        ..walkIn = started.walkIn
        ..discount = started.discount
        ..paidNow = started.paidNow
        ..mode = started.mode
        ..wallet = started.wallet;
      _current.cart.replaceFrom(started.cart.toServerCart(), [for (final l in started.cart.lines) l.product]);
    }
  }
}
