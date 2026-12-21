import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import '../core/constants.dart';
import '../core/pos_cart.dart';
import '../core/stock_rules.dart';

/// The open cart on the New Sale screen: every line with its quantity, unit, price and line total, controls to
/// change or remove a line, the running total and the Checkout button. Nothing here saves anything.
class PosCartPanel extends StatelessWidget {
  final PosCart cart;
  final VoidCallback onChanged;
  final void Function(CartLine line) onEditQuantity;
  final void Function(CartLine line) onIncrement;
  final VoidCallback onCheckout;
  final VoidCallback onClear;
  final String customerLabel;
  final VoidCallback? onCustomerTap;
  final double maxListHeight;
  final double discount; // on the whole bill; the total shown is after it

  const PosCartPanel({
    super.key,
    required this.cart,
    required this.onChanged,
    required this.onEditQuantity,
    required this.onIncrement,
    required this.onCheckout,
    required this.onClear,
    required this.customerLabel,
    this.onCustomerTap,
    this.maxListHeight = 190,
    this.discount = 0.0,
  });

  @override
  Widget build(BuildContext context) {
    final lines = cart.lines;
    return Container(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 12),
      decoration: BoxDecoration(
        color: AppConstants.surfaceWhite,
        borderRadius: const BorderRadius.vertical(top: Radius.circular(24)),
        border: Border.all(color: AppConstants.softBorder),
        boxShadow: [BoxShadow(color: Colors.black.withValues(alpha: 0.06), blurRadius: 16, offset: const Offset(0, -4))],
      ),
      child: SafeArea(
        top: false,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                const Icon(Icons.shopping_cart_outlined, color: AppConstants.deepEmerald, size: 20),
                const SizedBox(width: 6),
                Text('Cart (${lines.length}) / کارٹ',
                    style: const TextStyle(color: AppConstants.charcoal, fontWeight: FontWeight.bold, fontSize: 15)),
                const Spacer(),
                Flexible(
                  child: ActionChip(
                    key: const Key('cart_customer_chip'),
                    avatar: const Icon(Icons.person_outline, size: 16, color: AppConstants.deepEmerald),
                    label: Text(customerLabel, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 12)),
                    onPressed: onCustomerTap,
                    visualDensity: VisualDensity.compact,
                  ),
                ),
                if (lines.isNotEmpty)
                  IconButton(
                    key: const Key('cart_clear'),
                    tooltip: 'Clear cart',
                    icon: const Icon(Icons.delete_sweep_outlined, color: AppConstants.textMuted),
                    onPressed: onClear,
                  ),
              ],
            ),
            if (lines.isEmpty)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 10),
                child: Text('Tap + on a product, or tap the mic and say "2 kilo chawal".\n'
                    'پروڈکٹ پر + دبائیں یا مائیک دبا کر بولیں',
                    textAlign: TextAlign.center, style: TextStyle(color: AppConstants.textMuted, fontSize: 12)),
              )
            else
              ConstrainedBox(
                constraints: BoxConstraints(maxHeight: maxListHeight),
                child: ListView.separated(
                  shrinkWrap: true,
                  itemCount: lines.length,
                  separatorBuilder: (_, __) => const Divider(height: 1, color: AppConstants.softBorder),
                  itemBuilder: (ctx, i) => _lineRow(lines[i]),
                ),
              ),
            const SizedBox(height: 8),
            Row(
              children: [
                const Text('Total:', style: TextStyle(color: AppConstants.charcoal, fontWeight: FontWeight.bold, fontSize: 17)),
                const SizedBox(width: 8),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text('Rs. ${formatQty((cart.subtotal - discount).clamp(0.0, double.infinity))}',
                          key: const Key('cart_total'),
                          style: GoogleFonts.instrumentSerif(
                              color: AppConstants.mutedTerracotta, fontWeight: FontWeight.bold, fontSize: 24)),
                      if (discount > 0 && lines.isNotEmpty)
                        Text('after Rs. ${formatQty(discount)} discount',
                            key: const Key('cart_discount'),
                            style: const TextStyle(color: AppConstants.textMuted, fontSize: 11)),
                    ],
                  ),
                ),
                SizedBox(
                  height: 48,
                  child: ElevatedButton.icon(
                    key: const Key('cart_checkout'),
                    onPressed: lines.isEmpty ? null : onCheckout,
                    icon: const Icon(Icons.point_of_sale, color: Colors.white, size: 20),
                    label: const Text('CHECKOUT', style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold)),
                    style: ElevatedButton.styleFrom(
                      backgroundColor: AppConstants.deepEmerald,
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                      elevation: 0,
                    ),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _lineRow(CartLine line) {
    final p = line.product;
    return Padding(
      key: Key('cart_line_${p.id}'),
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(p.name,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(color: AppConstants.charcoal, fontWeight: FontWeight.w600, fontSize: 14)),
                Text('${formatQty(line.quantity)} ${p.unit} × Rs. ${formatQty(p.sellingPrice)} = Rs. ${formatQty(line.lineTotal)}',
                    key: Key('cart_line_text_${p.id}'),
                    style: const TextStyle(color: AppConstants.textMuted, fontSize: 12)),
              ],
            ),
          ),
          _icon(Key('cart_minus_${p.id}'), Icons.remove_circle_outline, AppConstants.mutedTerracotta, 'One less', () {
            cart.decrement(p);
            onChanged();
          }),
          InkWell(
            key: Key('cart_qty_${p.id}'),
            onTap: () => onEditQuantity(line),
            borderRadius: BorderRadius.circular(8),
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
              decoration: BoxDecoration(
                  color: AppConstants.creamBg,
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(color: AppConstants.softBorder)),
              child: Text('${formatQty(line.quantity)} ${p.unit}',
                  style: const TextStyle(color: AppConstants.charcoal, fontWeight: FontWeight.bold, fontSize: 13)),
            ),
          ),
          _icon(Key('cart_plus_${p.id}'), Icons.add_circle_outline, AppConstants.deepEmerald, 'One more',
              () => onIncrement(line)),
          _icon(Key('cart_remove_${p.id}'), Icons.delete_outline, AppConstants.alertRed, 'Remove', () {
            cart.remove(p.id);
            onChanged();
          }),
        ],
      ),
    );
  }

  Widget _icon(Key key, IconData icon, Color color, String tip, VoidCallback onTap) => IconButton(
        key: key,
        tooltip: tip,
        icon: Icon(icon, color: color, size: 22),
        visualDensity: VisualDensity.compact,
        padding: EdgeInsets.zero,
        constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
        onPressed: onTap,
      );
}
