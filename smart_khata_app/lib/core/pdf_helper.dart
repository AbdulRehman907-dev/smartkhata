import 'dart:async';
import 'dart:typed_data';

import 'package:intl/intl.dart';
import 'package:pdf/pdf.dart';
import 'package:pdf/widgets.dart' as pw;
import 'package:printing/printing.dart';

/// PDF building blocks shared by receipts and customer statements.
class PdfHelper {
  static pw.ThemeData? _theme;

  /// Noto fonts so Urdu names print (downloaded once and cached by `printing`).
  /// Offline the built-in fonts are used; English text still prints.
  static Future<pw.ThemeData> theme() async {
    if (_theme != null) return _theme!;
    try {
      final fonts = await Future.wait([
        PdfGoogleFonts.notoSansRegular(),
        PdfGoogleFonts.notoSansBold(),
        PdfGoogleFonts.notoNaskhArabicRegular(),
      ]).timeout(const Duration(seconds: 8));
      _theme = pw.ThemeData.withFont(base: fonts[0], bold: fonts[1], fontFallback: [fonts[2]]);
    } catch (_) {
      return pw.ThemeData.base(); // not cached, so the next PDF tries the fonts again
    }
    return _theme!;
  }

  static String money(num v) => NumberFormat('#,##0').format(v);

  /// 2.0 -> "2", 1.5625 -> "1.56"
  static String qty(num v) {
    final d = v.toDouble();
    return d == d.roundToDouble() ? d.toStringAsFixed(0) : d.toStringAsFixed(2).replaceFirst(RegExp(r'0+$'), '');
  }

  static String date(String? ts, {String pattern = 'dd MMM yyyy'}) {
    final dt = DateTime.tryParse(ts ?? '')?.toLocal();
    return dt == null ? '' : DateFormat(pattern).format(dt);
  }

  /// Opens the share sheet with the PDF attached (WhatsApp, email, Drive, print...).
  static Future<void> share(Uint8List bytes, String filename) =>
      Printing.sharePdf(bytes: bytes, filename: filename.replaceAll(RegExp(r'[^\w\-.]+'), '_'));

  // ── Monthly customer statement ───────────────────────────────────────────
  static const _green = PdfColor.fromInt(0xFF0F5132);
  static const _soft = PdfColor.fromInt(0xFFE8F3EC);
  static const _grey = PdfColor.fromInt(0xFF6B7280);

  static Future<Uint8List> buildStatement(Map<String, dynamic> st, {required String storeName}) async {
    final doc = pw.Document(theme: await theme());
    final customer = (st['customer'] as Map?) ?? {};
    final totals = (st['totals'] as Map?) ?? {};
    final entries = (st['entries'] as List?) ?? [];
    final products = (st['products'] as List?) ?? [];
    num t(String k) => (totals[k] ?? 0) as num;

    pw.Widget box(String label, num value, {bool strong = false}) => pw.Expanded(
          child: pw.Container(
            margin: const pw.EdgeInsets.only(right: 6),
            padding: const pw.EdgeInsets.all(8),
            decoration: pw.BoxDecoration(color: strong ? _green : _soft, borderRadius: pw.BorderRadius.circular(6)),
            child: pw.Column(crossAxisAlignment: pw.CrossAxisAlignment.start, children: [
              pw.Text(label, style: pw.TextStyle(fontSize: 8, color: strong ? PdfColors.white : _grey)),
              pw.SizedBox(height: 2),
              pw.Text('Rs. ${money(value)}',
                  style: pw.TextStyle(fontSize: 12, fontWeight: pw.FontWeight.bold, color: strong ? PdfColors.white : _green)),
            ]),
          ),
        );

    pw.Widget table(List<String> headers, List<List<String>> rows, Map<int, pw.TableColumnWidth> widths) =>
        pw.TableHelper.fromTextArray(
          headers: headers,
          data: rows,
          columnWidths: widths,
          headerStyle: pw.TextStyle(fontSize: 9, fontWeight: pw.FontWeight.bold, color: PdfColors.white),
          headerDecoration: const pw.BoxDecoration(color: _green),
          cellStyle: const pw.TextStyle(fontSize: 8.5),
          cellAlignment: pw.Alignment.centerRight,
          cellAlignments: {0: pw.Alignment.centerLeft, 1: pw.Alignment.centerLeft},
          oddRowDecoration: const pw.BoxDecoration(color: PdfColor.fromInt(0xFFF7F7F5)),
          cellPadding: const pw.EdgeInsets.symmetric(horizontal: 5, vertical: 4),
        );

    final entryRows = <List<String>>[
      ['', 'Opening balance', '', '', money(st['opening_balance'] ?? 0)],
      ...entries.map((e) {
        final type = e['type'];
        String details;
        if (type == 'sale') {
          final items = ((e['items'] as List?) ?? [])
              .map((i) => '${i['product_name']} ${qty(i['quantity'] ?? 0)} x ${money(i['unit_price'] ?? 0)}')
              .join(', ');
          final paid = (e['paid_now'] ?? 0) as num;
          details = '${e['reference']}: $items${paid > 0 ? ' (paid Rs. ${money(paid)})' : ''}';
        } else if (type == 'payment') {
          details = 'Payment received (${e['reference']})';
        } else {
          details = e['reference']?.toString() ?? 'Return';
        }
        final debit = (e['debit'] ?? 0) as num;
        final credit = (e['credit'] ?? 0) as num;
        return [
          date(e['date'], pattern: 'dd MMM'),
          details,
          debit > 0 ? money(debit) : '',
          credit > 0 ? money(credit) : '',
          money(e['balance'] ?? 0),
        ];
      }),
    ];

    doc.addPage(pw.MultiPage(
      pageFormat: PdfPageFormat.a4,
      margin: const pw.EdgeInsets.all(28),
      header: (ctx) => pw.Column(crossAxisAlignment: pw.CrossAxisAlignment.start, children: [
        pw.Row(mainAxisAlignment: pw.MainAxisAlignment.spaceBetween, children: [
          pw.Text(storeName, style: pw.TextStyle(fontSize: 16, fontWeight: pw.FontWeight.bold, color: _green)),
          pw.Text('Khata Statement', style: pw.TextStyle(fontSize: 12, fontWeight: pw.FontWeight.bold)),
        ]),
        pw.SizedBox(height: 2),
        pw.Row(mainAxisAlignment: pw.MainAxisAlignment.spaceBetween, children: [
          pw.Text('${customer['name'] ?? ''}${(customer['phone'] ?? '').toString().isNotEmpty ? '  |  ${customer['phone']}' : ''}',
              style: const pw.TextStyle(fontSize: 10)),
          pw.Text(st['month_label']?.toString() ?? '', style: const pw.TextStyle(fontSize: 10)),
        ]),
        pw.Divider(color: _green, thickness: 1),
      ]),
      footer: (ctx) => pw.Row(mainAxisAlignment: pw.MainAxisAlignment.spaceBetween, children: [
        pw.Text('Smart Khata | printed ${DateFormat('dd MMM yyyy, hh:mm a').format(DateTime.now())}',
            style: const pw.TextStyle(fontSize: 7, color: _grey)),
        pw.Text('Page ${ctx.pageNumber} of ${ctx.pagesCount}', style: const pw.TextStyle(fontSize: 7, color: _grey)),
      ]),
      build: (ctx) => [
        pw.Row(children: [
          box('Opening balance', (st['opening_balance'] ?? 0) as num),
          box('Purchases', t('purchases')),
          box('Added to khata (debit)', t('debit')),
          box('Payments (credit)', t('payments') + t('returns')),
          box('Closing balance', (st['closing_balance'] ?? 0) as num, strong: true),
        ]),
        pw.SizedBox(height: 14),
        pw.Text('Products bought this month', style: pw.TextStyle(fontSize: 11, fontWeight: pw.FontWeight.bold)),
        pw.SizedBox(height: 4),
        if (products.isEmpty)
          pw.Text('No purchases this month.', style: const pw.TextStyle(fontSize: 9, color: _grey))
        else
          table(
            ['Product', 'Qty', 'Amount', 'Paid', 'On khata'],
            [
              ...products.map((p) => [
                    '${p['product_name']}',
                    qty(p['quantity'] ?? 0),
                    money(p['amount'] ?? 0),
                    money(p['paid'] ?? 0),
                    money(p['on_credit'] ?? 0),
                  ]),
              ['Total', '', money(t('purchases')), money(t('paid_at_sale')), money(t('debit'))],
            ],
            {0: const pw.FlexColumnWidth(4), 1: const pw.FixedColumnWidth(44)},
          ),
        pw.SizedBox(height: 14),
        pw.Text('Account history (debit = added to khata, credit = paid)',
            style: pw.TextStyle(fontSize: 11, fontWeight: pw.FontWeight.bold)),
        pw.SizedBox(height: 4),
        table(
          ['Date', 'Details', 'Debit', 'Credit', 'Balance'],
          entryRows,
          {0: const pw.FixedColumnWidth(42), 1: const pw.FlexColumnWidth(5)},
        ),
        pw.SizedBox(height: 10),
        pw.Align(
          alignment: pw.Alignment.centerRight,
          child: pw.Text(
            ((st['closing_balance'] ?? 0) as num) >= 0
                ? 'Amount due: Rs. ${money(st['closing_balance'] ?? 0)}'
                : 'Advance with shop: Rs. ${money(-((st['closing_balance'] ?? 0) as num))}',
            style: pw.TextStyle(fontSize: 12, fontWeight: pw.FontWeight.bold, color: _green),
          ),
        ),
      ],
    ));
    return doc.save();
  }
}
