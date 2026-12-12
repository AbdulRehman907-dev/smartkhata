import 'package:flutter_test/flutter_test.dart';
import 'package:smart_khata_app/core/period_cash.dart';

void main() {
  // build 7 phone: on "All Time" the Cash card showed PKR 0, because it was always today's server figure.
  test('money paid at the sale is added up for the chosen orders', () {
    final orders = [
      {'payment_method': 'cash', 'total_amount': 500, 'amount_paid_now': 500},
      {'payment_method': 'partial', 'total_amount': 1000, 'amount_paid_now': 300},
      {'payment_method': 'credit', 'total_amount': 800, 'amount_paid_now': 0},
      {'payment_method': 'jazzcash', 'total_amount': 200, 'amount_paid_now': 200},
    ];
    expect(paidAtSale(orders), 1000);
  });

  test('an older order without the paid amount counts in full unless it went on khata', () {
    final orders = [
      {'payment_method': 'cash', 'total_amount': 450},
      {'payment_method': 'credit', 'total_amount': 700},
    ];
    expect(paidAtSale(orders), 450);
  });

  test('no orders means nothing received', () {
    expect(paidAtSale(const []), 0);
  });

  // The period cards ask the server for these Pakistan dates, so every order counts, not only the latest 100.
  group('dates of a dashboard period', () {
    final at = DateTime.utc(2026, 12, 12, 20, 30); // 01:30 on 13 Dec in Pakistan
    test('this week is the last 7 Pakistan days', () {
      expect(periodDates('This Week', at), (start: '2026-12-07', end: '2026-12-13'));
    });
    test('this month starts on the 1st', () {
      expect(periodDates('This Month', at), (start: '2026-12-01', end: '2026-12-13'));
    });
    test('all time starts before any shop', () {
      expect(periodDates('All Time', at), (start: '2000-01-01', end: '2026-12-13'));
    });
    test('today uses the dashboard figures', () {
      expect(periodDates('Today', at), isNull);
    });
  });
}
