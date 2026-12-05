/// Which salaries of a payroll month are paid and what is left (UC-07: each salary is marked paid,
/// on the Payroll screen or by voice). Kept out of the widget so it can be tested.
library;

double _salary(dynamic line) => ((line['calculated_salary'] ?? 0) as num).toDouble();

bool _isPaid(dynamic line) => line['paid'] == true;

class PayrollProgress {
  final int paidCount;
  final int count;
  final double paidAmount;
  final double toPay;
  final List<String> _wallets;

  const PayrollProgress._(this.paidCount, this.count, this.paidAmount, this.toPay, this._wallets);

  factory PayrollProgress.of(List<dynamic> lines) {
    var paidCount = 0;
    var paidAmount = 0.0, toPay = 0.0;
    final wallets = <String>[];
    for (final l in lines) {
      if (_isPaid(l)) {
        paidCount++;
        paidAmount += _salary(l);
        final wallet = l['paid_wallet']?.toString().toUpperCase();
        if (wallet != null && !wallets.contains(wallet)) wallets.add(wallet);
      } else {
        toPay += _salary(l);
      }
    }
    return PayrollProgress._(paidCount, lines.length, paidAmount, toPay, wallets);
  }

  bool get anyPaid => paidCount > 0;

  bool get allPaid => count > 0 && paidCount == count;

  /// 'JAZZCASH, CASH': the wallets the paid salaries came from (one may have been paid by voice
  /// from a different wallet than the rest); null while nothing is paid.
  String? get paidFrom => _wallets.isEmpty ? null : _wallets.join(', ');
}

/// 'PAID · JAZZCASH' for a paid salary, null when it is still to be paid.
String? paidLabel(dynamic line) {
  if (!_isPaid(line)) return null;
  final wallet = line['paid_wallet'];
  return wallet == null ? 'PAID' : 'PAID · ${wallet.toString().toUpperCase()}';
}
