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

/// The Pakistan dates (YYYY-MM-DD) a dashboard period covers, to ask the server's report for, so every order in
/// the period counts and not only the latest 100 the order list returns. Null for Today, which has its own figures.
({String start, String end})? periodDates(String period, DateTime now) {
  final pk = now.toUtc().add(const Duration(hours: 5)); // Pakistan time, UTC+5 all year
  final today = DateTime.utc(pk.year, pk.month, pk.day);
  String day(DateTime d) =>
      '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';
  switch (period) {
    case 'This Week':
      return (start: day(today.subtract(const Duration(days: 6))), end: day(today));
    case 'This Month':
      return (start: day(DateTime.utc(today.year, today.month, 1)), end: day(today));
    case 'All Time':
      return (start: '2000-01-01', end: day(today));
  }
  return null;
}
