import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:intl/intl.dart';
import '../core/constants.dart';

String _formatMoney(num val) => NumberFormat('#,##0').format(val);

/// The Cash card's sheet: what is in the cash box and each wallet now, and a button to the cash book.
void showWalletBreakdownSheet(BuildContext context,
    {required Map<String, dynamic> wallets, required VoidCallback onViewCashbook}) {
  final cash = (wallets['cash'] ?? 0.0).toDouble();
  final jazzcash = (wallets['jazzcash'] ?? 0.0).toDouble();
  final easypaisa = (wallets['easypaisa'] ?? 0.0).toDouble();
  final bank = (wallets['bank'] ?? 0.0).toDouble();
  final nayapay = (wallets['nayapay'] ?? 0.0).toDouble();
  final total = cash + jazzcash + easypaisa + bank + nayapay;

  showModalBottomSheet(
    context: context,
    // Taller than the default half-screen limit: let it open fully, scroll if needed, stay above the gesture bar
    isScrollControlled: true,
    useSafeArea: true,
    backgroundColor: AppConstants.surfaceWhite,
    shape: const RoundedRectangleBorder(
      borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
    ),
    builder: (ctx) => SafeArea(
      top: false,
      child: SingleChildScrollView(
        padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 20),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Center(
              child: Container(
                width: 40,
                height: 4,
                margin: const EdgeInsets.only(bottom: 16),
                decoration: BoxDecoration(
                  color: AppConstants.textMuted.withValues(alpha: 0.3),
                  borderRadius: BorderRadius.circular(2),
                ),
              ),
            ),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Flexible(
                  child: Text(
                    'کیش دراز اور ڈیجیٹل والیٹس',
                    style: GoogleFonts.instrumentSerif(
                      fontSize: 22,
                      fontWeight: FontWeight.bold,
                      color: AppConstants.charcoal,
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                  decoration: BoxDecoration(
                    color: AppConstants.softGreenChip,
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: Text(
                    'کل: PKR ${_formatMoney(total)}',
                    style: GoogleFonts.inter(
                      fontSize: 12,
                      fontWeight: FontWeight.bold,
                      color: AppConstants.deepEmerald,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 6),
            Text(
              'Cash Register & Digital Payment Accounts',
              style: GoogleFonts.inter(fontSize: 12, color: AppConstants.textMuted),
            ),
            const SizedBox(height: 16),
            _buildWalletTile(Icons.payments_outlined, 'Dukaan Cash Box (دکان کیش)', cash, AppConstants.deepEmerald),
            _buildWalletTile(Icons.phone_android, 'JazzCash (جاز کیش)', jazzcash, const Color(0xFFC42D2D)),
            _buildWalletTile(Icons.account_balance_wallet, 'EasyPaisa (ایزی پیسہ)', easypaisa, const Color(0xFF0D9488)),
            _buildWalletTile(Icons.account_balance, 'Bank Account / Raast (بینک)', bank, const Color(0xFF2563EB)),
            _buildWalletTile(Icons.credit_card, 'NayaPay (نیا پے)', nayapay, const Color(0xFFEA580C)),
            const SizedBox(height: 16),
            SizedBox(
              width: double.infinity,
              child: ElevatedButton.icon(
                onPressed: () {
                  Navigator.pop(ctx);
                  onViewCashbook();
                },
                icon: const Icon(Icons.menu_book, color: Colors.white, size: 18),
                label: Text('مکمل کیش بک دیکھیں (View Cashbook)',
                    style: GoogleFonts.inter(fontWeight: FontWeight.bold, color: Colors.white)),
                style: ElevatedButton.styleFrom(
                  backgroundColor: AppConstants.deepEmerald,
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                  padding: const EdgeInsets.symmetric(vertical: 12),
                ),
              ),
            ),
          ],
        ),
      ),
    ),
  );
}

Widget _buildWalletTile(IconData icon, String label, double amount, Color iconColor) {
  return Container(
    margin: const EdgeInsets.only(bottom: 8),
    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
    decoration: BoxDecoration(
      color: AppConstants.creamBg.withValues(alpha: 0.6),
      borderRadius: BorderRadius.circular(12),
      border: Border.all(color: AppConstants.softBorder),
    ),
    child: Row(
      children: [
        Container(
          padding: const EdgeInsets.all(8),
          decoration: BoxDecoration(
            color: iconColor.withValues(alpha: 0.12),
            borderRadius: BorderRadius.circular(8),
          ),
          child: Icon(icon, color: iconColor, size: 20),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Text(
            label,
            style: GoogleFonts.inter(fontSize: 13, fontWeight: FontWeight.w600, color: AppConstants.charcoal),
          ),
        ),
        Text(
          'PKR ${_formatMoney(amount)}',
          style: GoogleFonts.inter(fontSize: 14, fontWeight: FontWeight.bold, color: AppConstants.charcoal),
        ),
      ],
    ),
  );
}
