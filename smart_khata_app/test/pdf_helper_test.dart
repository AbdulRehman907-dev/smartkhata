import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:smart_khata_app/core/pdf_helper.dart';
import 'package:smart_khata_app/core/receipt_helper.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('quantity formatting', () {
    expect(PdfHelper.qty(2.0), '2');
    expect(PdfHelper.qty(1.5625), '1.56');
    expect(PdfHelper.qty(0.5), '0.5');
  });

  test('monthly statement builds a PDF', () async {
    final st = {
      'customer': {'id': 'c1', 'name': 'Muhammad Ali', 'phone': '03001234567'},
      'month': '2026-11',
      'month_label': 'November 2026',
      'opening_balance': 200,
      'closing_balance': 1670,
      'totals': {'purchases': 2710, 'paid_at_sale': 240, 'debit': 2470, 'credit': 1000, 'payments': 1000, 'returns': 0},
      'entries': [
        {
          'type': 'sale', 'date': '2026-11-05T10:00:00+00:00', 'reference': 'Invoice #12',
          'items': [{'product_name': 'Basmati Rice', 'quantity': 5.0, 'unit_price': 320, 'line_total': 1600}],
          'total': 1600, 'paid_now': 0, 'debit': 1600, 'credit': 0, 'balance': 1800,
        },
        {'type': 'payment', 'date': '2026-11-20T10:00:00+00:00', 'reference': 'Cash', 'debit': 0, 'credit': 1000, 'balance': 800},
      ],
      'products': [
        {'product_name': 'Basmati Rice', 'quantity': 7.0, 'amount': 2240, 'on_credit': 2000, 'paid': 240},
      ],
    };
    final bytes = await PdfHelper.buildStatement(st, storeName: 'Tariq Kiryana Store');
    expect(ascii.decode(bytes.sublist(0, 4)), '%PDF');
  });

  test('receipt builds a PDF', () async {
    final order = {
      'id': 'abc', 'invoice_no': 7, 'customer_name': 'Muhammad Ali', 'total_amount': 1640,
      'amount_paid_now': 0, 'amount_added_to_khata': 1640, 'payment_method': 'credit',
      'created_at': '2026-11-30T17:00:00+00:00',
      'line_items': [
        {'product_name': 'Cooking Oil', 'quantity': 2.0, 'unit_price': 470, 'line_total': 940},
        {'product_name': 'Chakki Atta', 'quantity': 5.0, 'unit_price': 140, 'line_total': 700},
      ],
    };
    final bytes = await ReceiptHelper.buildReceiptPdf(order, storeName: 'Tariq Kiryana Store');
    expect(ascii.decode(bytes.sublist(0, 4)), '%PDF');
  });
}
