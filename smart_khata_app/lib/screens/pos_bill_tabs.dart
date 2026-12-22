import 'package:flutter/material.dart';
import '../core/constants.dart';
import '../core/open_bills.dart';
import '../core/stock_rules.dart';

/// The open bills on the New Sale screen, one tab each (customer and total), and "New" for the next customer.
/// Locked while a voice command or a sale is being handled, so nothing lands on the wrong bill.
class PosBillTabs extends StatefulWidget {
  final OpenBills bills;
  final void Function(OpenBill bill) onSelect;
  final VoidCallback onNew;
  final bool locked;

  const PosBillTabs({super.key, required this.bills, required this.onSelect, required this.onNew, this.locked = false});

  @override
  State<PosBillTabs> createState() => _PosBillTabsState();
}

class _PosBillTabsState extends State<PosBillTabs> {
  (OpenBill, String)? _shown;

  String _text(OpenBill b) => b.cart.isEmpty ? b.label : '${b.label} • Rs. ${formatQty(b.total)}';

  @override
  Widget build(BuildContext context) {
    final bills = widget.bills;
    final locked = widget.locked;
    // When the bill or its total changes its tab comes into view (only then: the cashier may be scrolling the tabs).
    // "New" stays put at the end however many bills are open.
    final now = (bills.current, _text(bills.current));
    if (_shown != now) {
      _shown = now;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        final tab = GlobalObjectKey(bills.current).currentContext;
        if (tab != null && tab.mounted) Scrollable.ensureVisible(tab, alignment: 0.5);
      });
    }
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 16),
      child: Row(children: [
        Expanded(
          child: SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(children: [
              for (final b in bills.all)
                Padding(
                  key: GlobalObjectKey(b),
                  padding: const EdgeInsets.only(right: 8),
                  child: ChoiceChip(
                    key: Key('bill_${b.number}'),
                    selected: b == bills.current,
                    showCheckmark: false,
                    selectedColor: AppConstants.deepEmerald,
                    backgroundColor: AppConstants.surfaceWhite,
                    visualDensity: VisualDensity.compact,
                    label: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 180),
                      child: Text(
                        _text(b),
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                            fontSize: 13,
                            fontWeight: FontWeight.w600,
                            color: b == bills.current ? Colors.white : AppConstants.charcoal),
                      ),
                    ),
                    onSelected: locked ? null : (_) => widget.onSelect(b),
                  ),
                ),
            ]),
          ),
        ),
        const SizedBox(width: 8),
        ActionChip(
          key: const Key('new_bill'),
          tooltip: 'New bill for the next customer',
          avatar: const Icon(Icons.add, size: 18, color: AppConstants.deepEmerald),
          label: const Text('New', style: TextStyle(fontSize: 13, color: AppConstants.deepEmerald)),
          backgroundColor: AppConstants.surfaceWhite,
          visualDensity: VisualDensity.compact,
          onPressed: locked ? null : widget.onNew,
        ),
      ]),
    );
  }
}
