import 'package:flutter_test/flutter_test.dart';
import 'package:smart_khata_app/core/khata_balance.dart';

void main() {
  test('money owed is a due', () {
    final b = KhataBalance.of(16250);
    expect(b.kind, BalanceKind.due);
    expect(b.label, 'Due');
    expect(b.pkr, 'PKR 16250');
  });

  test('a balance under zero is an advance, never "Cleared PKR -750"', () {
    final b = KhataBalance.of(-750);
    expect(b.kind, BalanceKind.advance);
    expect(b.label, 'Advance');
    expect(b.pkr, 'PKR 750');
  });

  test('nothing owed either way is cleared', () {
    for (final v in [0.0, 0.3, -0.4]) {
      final b = KhataBalance.of(v);
      expect(b.kind, BalanceKind.cleared, reason: '$v');
      expect(b.pkr, 'PKR 0', reason: '$v');
    }
  });

  test('the payment dialog says when money becomes an advance', () {
    expect(paymentHint(16250, 17000), 'Only PKR 16250 is due: PKR 750 will be kept as an advance.');
    expect(paymentHint(-750, 500), 'Nothing is due: all PKR 500 will be kept as an advance.');
    expect(paymentHint(0, 500), 'Nothing is due: all PKR 500 will be kept as an advance.');
    expect(paymentHint(16250, 5000), 'Still due after this: PKR 11250');
    expect(paymentHint(16250, 16250), 'This clears the khata.');
    expect(paymentHint(16250, null), isNull);
    expect(paymentHint(16250, 0), isNull);
  });

  test('totals keep dues and advances apart', () {
    final t = KhataTotals.of([16250, -750, 0, 1200, -50]);
    expect(t.due, 17450);
    expect(t.advance, 800);
    expect(t.dueCount, 2);
    expect(t.advanceCount, 2);
  });
}
