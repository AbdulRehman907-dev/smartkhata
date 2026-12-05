/// How a customer's khata balance is shown: a balance under zero is an advance the shop holds,
/// not "Cleared PKR -750". Kept out of the widgets so it can be tested.
library;

enum BalanceKind { due, advance, cleared }

class KhataBalance {
  final BalanceKind kind;

  /// Always zero or more, whole rupees.
  final double amount;

  const KhataBalance._(this.kind, this.amount);

  factory KhataBalance.of(double balanceDue) {
    final rounded = balanceDue.roundToDouble();
    if (rounded > 0) return KhataBalance._(BalanceKind.due, rounded);
    if (rounded < 0) return KhataBalance._(BalanceKind.advance, -rounded);
    return const KhataBalance._(BalanceKind.cleared, 0);
  }

  String get label => switch (kind) {
        BalanceKind.due => 'Due',
        BalanceKind.advance => 'Advance',
        BalanceKind.cleared => 'Cleared',
      };

  String get pkr => 'PKR ${amount.toStringAsFixed(0)}';
}

/// What the khata will show after a payment of [amount], so paying more than is owed
/// never silently turns into an advance. Null until an amount is typed.
String? paymentHint(double balanceDue, double? amount) {
  if (amount == null || amount <= 0) return null;
  final b = KhataBalance.of(balanceDue);
  final owed = b.kind == BalanceKind.due ? b.amount : 0.0;
  String pkr(double v) => 'PKR ${v.toStringAsFixed(0)}';
  if (owed == 0) return 'Nothing is due: all ${pkr(amount)} will be kept as an advance.';
  if (amount > owed + 0.5) return 'Only ${pkr(owed)} is due: ${pkr(amount - owed)} will be kept as an advance.';
  final left = owed - amount;
  return left >= 0.5 ? 'Still due after this: ${pkr(left)}' : 'This clears the khata.';
}

/// Dues and advances added up separately, as on the dashboard.
class KhataTotals {
  final double due;
  final double advance;
  final int dueCount;
  final int advanceCount;

  const KhataTotals._(this.due, this.advance, this.dueCount, this.advanceCount);

  factory KhataTotals.of(Iterable<double> balances) {
    var due = 0.0, advance = 0.0, dueCount = 0, advanceCount = 0;
    for (final b in balances.map(KhataBalance.of)) {
      if (b.kind == BalanceKind.due) {
        due += b.amount;
        dueCount++;
      } else if (b.kind == BalanceKind.advance) {
        advance += b.amount;
        advanceCount++;
      }
    }
    return KhataTotals._(due, advance, dueCount, advanceCount);
  }
}
