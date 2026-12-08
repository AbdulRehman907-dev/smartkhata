/// Buying price after adding stock: the average of the stock on hand and the new stock, weighted by quantity
/// (the owner's rule, 7 Dec 2026). The same rule as the server's `_average_cost` in inventory_service.py, so the
/// Add Stock preview shows what will be saved. Stock below zero counts as none; with no stock or no known price
/// the new price stands. Rounded to paisa.
double averageBuyingPrice({
  required double oldStock,
  required double oldPrice,
  required double addedQty,
  required double newPrice,
}) {
  final stock = oldStock < 0 ? 0.0 : oldStock;
  final average =
      (stock <= 0 || oldPrice <= 0) ? newPrice : (stock * oldPrice + addedQty * newPrice) / (stock + addedQty);
  return (average * 100).roundToDouble() / 100;
}
