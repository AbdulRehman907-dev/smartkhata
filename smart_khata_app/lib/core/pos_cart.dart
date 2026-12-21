/// The open cart on the New Sale (POS) screen, kept out of the widget so it can be tested.
///
/// A customer at the counter asks for items one by one ("2 kilo chawal", then "3 kilo cheeni"), changes or
/// removes one, and the whole cart is saved as one order at checkout. Nothing is saved and no stock moves
/// until then. A customer who is not in the customer list is a walk-in (one-time) customer: the order keeps
/// their name, if one is given, makes no customer record, and must be paid in full.
library;

import 'dart:math';

import '../models/customer.dart';
import '../models/product.dart';
import 'stock_rules.dart';

/// How the bill is paid: all of it now, none of it now (khata), or part of it now (the rest on the khata).
enum PayMode { full, credit, partial }

/// Wallets the money paid now can go to (the server's WALLETS).
const posWallets = ['cash', 'jazzcash', 'easypaisa', 'nayapay', 'bank'];

const walkInLabel = 'Walk-in Customer';

/// Shown when a walk-in customer's bill is put on credit or paid in part.
const walkInMustPayInFull = 'A walk-in (one-time) customer pays the whole bill now. To put it on a khata, '
    'add them as a customer first. / واک اِن کسٹمر پورا بل ابھی ادا کرتا ہے۔ ادھار کے لیے پہلے کسٹمر شامل کریں۔';

class CartLine {
  final Product product;
  double quantity;

  CartLine(this.product, this.quantity);

  double get lineTotal => product.sellingPrice * quantity;
}

class PosCart {
  final List<CartLine> _lines = [];

  List<CartLine> get lines => List.unmodifiable(_lines);
  bool get isEmpty => _lines.isEmpty;
  int get length => _lines.length;

  CartLine? lineFor(String productId) {
    for (final l in _lines) {
      if (l.product.id == productId) return l;
    }
    return null;
  }

  double qtyOf(String productId) => lineFor(productId)?.quantity ?? 0.0;

  double get subtotal => _lines.fold(0.0, (sum, l) => sum + l.lineTotal);

  /// Adds [qty] more of [p] (a new line, or more on its line). Returns why it cannot, or null when added.
  String? add(Product p, double qty) {
    if (qty <= 0) return 'The quantity must be more than zero.';
    final line = lineFor(p.id);
    final problem = stockShortfall(p, (line?.quantity ?? 0.0) + qty);
    if (problem != null) return problem;
    if (line != null) {
      line.quantity = _round(line.quantity + qty);
    } else {
      _lines.add(CartLine(p, _round(qty)));
    }
    return null;
  }

  /// Sets [p]'s line to [qty]; zero or less takes the line off. Returns why it cannot, or null when done.
  String? setQuantity(Product p, double qty) {
    if (qty <= 0) {
      remove(p.id);
      return null;
    }
    final problem = stockShortfall(p, qty);
    if (problem != null) return problem;
    final line = lineFor(p.id);
    if (line != null) {
      line.quantity = _round(qty);
    } else {
      _lines.add(CartLine(p, _round(qty)));
    }
    return null;
  }

  /// One less (the - button); the line goes when it reaches zero.
  void decrement(Product p) {
    final line = lineFor(p.id);
    if (line == null) return;
    setQuantity(p, line.quantity > 1 ? line.quantity - 1 : 0);
  }

  void remove(String productId) => _lines.removeWhere((l) => l.product.id == productId);

  void clear() => _lines.clear();

  /// The cart as the server's voice reader takes it (POST /ai/cart).
  List<Map<String, dynamic>> toServerCart() =>
      [for (final l in _lines) {'product_id': l.product.id, 'quantity': l.quantity}];

  /// Takes the cart the voice reader sent back. Lines are kept in the order they were first added.
  /// Returns false when a product is not in [catalogue] (the product list needs a refresh).
  bool replaceFrom(List<dynamic> serverLines, List<Product> catalogue) {
    final byId = {for (final p in catalogue) p.id: p};
    final next = <CartLine>[];
    var complete = true;
    for (final raw in serverLines) {
      final m = Map<String, dynamic>.from(raw as Map);
      final p = byId[m['product_id']];
      final q = (m['quantity'] as num?)?.toDouble() ?? 0.0;
      if (p == null) {
        complete = false;
        continue;
      }
      if (q > 0) next.add(CartLine(p, q));
    }
    final order = {for (var i = 0; i < _lines.length; i++) _lines[i].product.id: i};
    next.sort((a, b) => (order[a.product.id] ?? 1 << 20).compareTo(order[b.product.id] ?? 1 << 20));
    _lines
      ..clear()
      ..addAll(next);
    return complete;
  }

  /// "2 kg Basmati Rice, 3 kg Sugar"
  String summary() => _lines.map((l) => '${formatQty(l.quantity)} ${l.product.unit} ${l.product.name}').join(', ');
}

double _round(double v) => double.parse(v.toStringAsFixed(3));

/// The name a walk-in customer gave, tidied; null when none was given.
String? walkInName(String? typed) {
  final t = (typed ?? '').trim().replaceAll(RegExp(r'\s+'), ' ');
  if (t.isEmpty || t.toLowerCase() == walkInLabel.toLowerCase()) return null;
  return t.length > 80 ? t.substring(0, 80) : t;
}

final Random _random = Random.secure();

/// A sale's client_id: the time plus random letters, so two phones saving in the same millisecond never share one
/// (the server keeps the first and treats the second as the same sale sent again).
String newClientId(DateTime now) {
  const chars = 'abcdefghijklmnopqrstuvwxyz0123456789';
  final tail = List.generate(10, (_) => chars[_random.nextInt(chars.length)]).join();
  return 'order_${now.millisecondsSinceEpoch}_$tail';
}

/// What this bill puts on the customer's khata.
double khataAmount({required PosCart cart, required PayMode mode, double discount = 0.0, double paidNow = 0.0}) {
  final total = (cart.subtotal - discount).clamp(0.0, double.infinity).toDouble();
  return switch (mode) { PayMode.full => 0.0, PayMode.credit => total, PayMode.partial => total - paidNow };
}

/// The customer's khata after this bill when it goes past their credit limit, else null (no limit, or within it).
double? overCreditLimit(Customer? customer, double onKhata) {
  if (customer == null || customer.creditLimit <= 0 || onKhata <= 0) return null;
  final after = customer.balanceDue + onKhata;
  return after > customer.creditLimit + 1e-9 ? after : null;
}

/// Why the cart cannot be checked out as it is, or null when it can. Only the owner can go past a customer's credit
/// limit ([isOwner]); the server refuses it for an employee.
String? checkoutProblem({
  required PosCart cart,
  required PayMode mode,
  Customer? customer,
  double discount = 0.0,
  double paidNow = 0.0,
  bool isOwner = true,
}) {
  if (cart.isEmpty) return 'Cart is empty. Add products first.';
  if (mode != PayMode.full && customer == null) return walkInMustPayInFull;
  final total = (cart.subtotal - discount).clamp(0.0, double.infinity);
  if (discount < 0 || discount > cart.subtotal) return 'The discount must be between 0 and the subtotal.';
  if (mode == PayMode.partial && (paidNow <= 0 || paidNow > total)) {
    return 'Enter an amount paid now that is more than 0 and not more than the total.';
  }
  final after = overCreditLimit(customer, khataAmount(cart: cart, mode: mode, discount: discount, paidNow: paidNow));
  if (after != null && !isOwner) {
    return '${customer!.name}\'s credit limit is Rs. ${formatQty(customer.creditLimit)}; this bill takes the khata to '
        'Rs. ${formatQty(after)}. Only the owner can allow that.';
  }
  for (final l in cart.lines) {
    final problem = stockShortfall(l.product, l.quantity);
    if (problem != null) return '$problem. Lower the quantity.';
  }
  return null;
}

/// The order as POST /orders and the offline queue take it: one order for the whole cart.
Map<String, dynamic> buildOrderPayload({
  required PosCart cart,
  required PayMode mode,
  required String wallet,
  required String clientId,
  required DateTime now,
  Customer? customer,
  String? walkIn,
  double discount = 0.0,
  double paidNow = 0.0,
}) {
  final subtotal = cart.subtotal;
  final total = (subtotal - discount).clamp(0.0, double.infinity).toDouble();
  final paid = switch (mode) { PayMode.full => total, PayMode.partial => paidNow, PayMode.credit => 0.0 };
  final name = customer?.name ?? walkInName(walkIn);
  return {
    // Shown on the receipt until the server gives the invoice number
    'id': 'PENDING-${now.millisecondsSinceEpoch % 100000}',
    'line_items': [
      for (final l in cart.lines)
        {
          'product_id': l.product.id,
          'product_name': l.product.name,
          'unit_price': l.product.sellingPrice,
          'quantity': l.quantity,
          'line_total': l.lineTotal,
        }
    ],
    'subtotal': subtotal,
    'discount': discount,
    'total_amount': total,
    'payment_method': switch (mode) { PayMode.full => wallet, PayMode.credit => 'credit', PayMode.partial => 'partial' },
    if (mode == PayMode.partial) 'wallet': wallet,
    'customer_id': customer?.id,
    'customer_name': name ?? walkInLabel,
    'customer_phone': customer?.phone,
    'client_id': clientId,
    'amount_paid_now': paid,
    'amount_added_to_khata': total - paid,
    'created_at': now.toIso8601String(),
  };
}

/// What is read out (and shown) once before the order is saved.
String readBack({required PosCart cart, required PayMode mode, required String wallet, Customer? customer,
    String? walkIn, double discount = 0.0, double paidNow = 0.0}) {
  final total = (cart.subtotal - discount).clamp(0.0, double.infinity);
  final who = customer?.name ?? (walkInName(walkIn) != null ? '${walkInName(walkIn)} (walk-in)' : 'Walk-in');
  final how = switch (mode) {
    PayMode.full => wallet.toUpperCase(),
    PayMode.credit => 'on khata',
    PayMode.partial => 'Rs. ${formatQty(paidNow)} now, Rs. ${formatQty(total - paidNow)} on khata',
  };
  final disc = discount > 0 ? ' (discount Rs. ${formatQty(discount)})' : '';
  return '$who: ${cart.summary()}. Total Rs. ${formatQty(total)}$disc, $how.';
}

/// The part of a voice reply to speak: the Urdu, without symbols and without the English in brackets.
String spokenPart(String reply) {
  final noEnglish = reply.replaceAll(RegExp(r'\([^()]*[A-Za-z][^()]*\)'), ' ');
  final clean = noEnglish.replaceAll(RegExp(r'[^\p{L}\p{N}\s.,،۔:/-]', unicode: true), ' ');
  return clean.replaceAll(RegExp(r'\s+'), ' ').trim();
}
