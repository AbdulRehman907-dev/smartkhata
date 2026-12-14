/// Stock rules shared by the POS and the inventory screen, kept out of the widgets so they can be tested.
library;

import '../models/product.dart';

/// Low stock as the server, the dashboard and the voice assistant count it:
/// at or under the product's threshold (out of stock included).
bool isLowStock(Product p) => p.currentStock <= p.lowStockThreshold;

bool isOutOfStock(Product p) => p.currentStock <= 0;

/// The inventory chips: 0 all, 1 low stock, 2 out of stock.
List<Product> applyStockFilter(List<Product> products, int filter) => switch (filter) {
      1 => products.where(isLowStock).toList(),
      2 => products.where(isOutOfStock).toList(),
      _ => products,
    };

/// Can one more go into the cart? Never past the stock on hand.
bool canAddOne(double inCart, double stock) => inCart + 1 <= stock + 1e-9;

/// A stock quantity for display: 2.0 -> "2", 0.9000000000000057 -> "0.9", 36.599999999999994 -> "36.6".
String formatQty(num v) {
  final d = v.toDouble();
  final r = double.parse(d.toStringAsFixed(2));
  return r == r.roundToDouble() ? r.toStringAsFixed(0) : r.toStringAsFixed(2).replaceFirst(RegExp(r'0+$'), '');
}

String _qty(double v) => formatQty(v);

/// Why [qty] of [p] cannot be sold, or null when the stock covers it.
String? stockShortfall(Product p, double qty) {
  if (qty <= p.currentStock + 1e-9) return null;
  if (p.currentStock <= 0) return '${p.name} is out of stock';
  return 'Only ${_qty(p.currentStock)} ${p.unit} of ${p.name} in stock';
}
