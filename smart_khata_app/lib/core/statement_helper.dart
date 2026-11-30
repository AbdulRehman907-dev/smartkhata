import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:intl/intl.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'api_client.dart';
import 'constants.dart';
import 'pdf_helper.dart';

/// Monthly khata statement for one customer, shared as a PDF.
class StatementHelper {
  /// Asks which month (unless [month] is given, e.g. "2026-11"), downloads the
  /// statement from the server and opens the share sheet with the PDF.
  static Future<void> shareMonthlyStatement(BuildContext context,
      {required String customerId, required String customerName, String? month}) async {
    final messenger = ScaffoldMessenger.of(context);
    month ??= await _pickMonth(context, customerName);
    if (month == null) return;

    messenger.showSnackBar(const SnackBar(
      content: Text('اسٹیٹمنٹ تیار ہو رہی ہے... (Preparing statement)'),
      duration: Duration(seconds: 2),
    ));
    try {
      final st = await ApiClient().get('/customers/$customerId/statement?month=$month');
      final prefs = await SharedPreferences.getInstance();
      final store = prefs.getString(AppConstants.storeNameKey) ?? AppConstants.appName;
      final bytes = await PdfHelper.buildStatement(Map<String, dynamic>.from(st as Map), storeName: store);
      await PdfHelper.share(bytes, 'Statement_${customerName}_$month.pdf');
    } catch (e) {
      messenger.showSnackBar(SnackBar(
        content: Text('⚠️ ${e.toString().replaceAll(RegExp(r'\w*Exception: '), '')}'),
        backgroundColor: AppConstants.alertRed,
      ));
    }
  }

  static Future<String?> _pickMonth(BuildContext context, String customerName) {
    final now = DateTime.now();
    final months = List.generate(12, (i) => DateTime(now.year, now.month - i, 1));
    return showModalBottomSheet<String>(
      context: context,
      backgroundColor: Colors.white,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(20))),
      builder: (ctx) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 18, 20, 6),
              child: Text('$customerName — کس مہینے کی اسٹیٹمنٹ؟ (Which month?)',
                  style: GoogleFonts.inter(fontWeight: FontWeight.bold, fontSize: 15)),
            ),
            Flexible(
              child: ListView(
                shrinkWrap: true,
                children: [
                  for (final m in months)
                    ListTile(
                      leading: const Icon(Icons.calendar_month_outlined, color: AppConstants.deepEmerald),
                      title: Text(DateFormat('MMMM yyyy').format(m), style: GoogleFonts.inter(fontSize: 14)),
                      trailing: m.month == now.month && m.year == now.year
                          ? Text('اس مہینے', style: GoogleFonts.inter(fontSize: 12, color: AppConstants.textMuted))
                          : null,
                      onTap: () => Navigator.pop(ctx, DateFormat('yyyy-MM').format(m)),
                    ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
