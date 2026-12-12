/// Money received at the moment of sale for these orders: cash and wallet sales in full,
/// the paid part of a partial sale, nothing for a sale put on khata.
/// Payments received later against khata are not in orders, so they are not counted here.
double paidAtSale(Iterable<dynamic> orders) {
  var sum = 0.0;
  for (final o in orders) {
    final paid = o['amount_paid_now'];
    if (paid is num) {
      sum += paid.toDouble();
    } else if ((o['payment_method'] ?? '').toString().toLowerCase() != 'credit') {
      sum += ((o['total_amount'] ?? 0) as num).toDouble();
    }
  }
  return sum;
}
