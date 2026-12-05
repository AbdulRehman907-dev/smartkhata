import 'package:flutter_test/flutter_test.dart';
import 'package:smart_khata_app/core/payroll_view.dart';

void main() {
  test('a salary paid on its own (or by voice) is counted as paid and left out of what is still to pay', () {
    final p = PayrollProgress.of([
      {'employee_name': 'Bilal', 'calculated_salary': 25000, 'paid': true, 'paid_wallet': 'jazzcash'},
      {'employee_name': 'Ali', 'calculated_salary': 20000.5, 'paid': false},
      {'employee_name': 'Asif', 'calculated_salary': 5000}, // older records have no 'paid'
    ]);
    expect(p.paidCount, 1);
    expect(p.anyPaid, isTrue);
    expect(p.allPaid, isFalse);
    expect(p.paidAmount, 25000);
    expect(p.toPay, 25000.5);
  });

  test('a month with nothing paid yet', () {
    final p = PayrollProgress.of([
      {'calculated_salary': 30000, 'paid': false},
    ]);
    expect(p.anyPaid, isFalse);
    expect(p.toPay, 30000);
  });

  test('a month paid from more than one wallet names each wallet once', () {
    final p = PayrollProgress.of([
      {'calculated_salary': 25000, 'paid': true, 'paid_wallet': 'jazzcash'}, // paid by voice
      {'calculated_salary': 20000, 'paid': true, 'paid_wallet': 'cash'},
      {'calculated_salary': 5000, 'paid': true, 'paid_wallet': 'cash'},
    ]);
    expect(p.paidFrom, 'JAZZCASH, CASH');
    expect(PayrollProgress.of([
      {'calculated_salary': 30000, 'paid': false},
    ]).paidFrom, isNull);
  });

  test('wallet label for a paid salary', () {
    expect(paidLabel({'paid': true, 'paid_wallet': 'jazzcash'}), 'PAID · JAZZCASH');
    expect(paidLabel({'paid': true}), 'PAID');
    expect(paidLabel({'paid': false}), isNull);
  });
}
