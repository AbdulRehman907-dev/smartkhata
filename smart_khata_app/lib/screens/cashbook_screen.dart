import 'dart:convert';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import '../core/api_client.dart';
import '../core/constants.dart';
import '../core/database_helper.dart';

/// Multi-wallet cash book (SRS UC-11, FR-08): balances per wallet, every
/// inflow and outflow with a running balance, expenses, and wallet transfers.
class CashbookScreen extends StatefulWidget {
  const CashbookScreen({super.key});

  @override
  State<CashbookScreen> createState() => _CashbookScreenState();
}

class _CashbookScreenState extends State<CashbookScreen> {
  static const wallets = ['cash', 'jazzcash', 'easypaisa', 'bank'];
  static const walletLabels = {
    'cash': 'Cash (کیش)',
    'jazzcash': 'JazzCash',
    'easypaisa': 'EasyPaisa',
    'bank': 'Bank',
    'nayapay': 'NayaPay',
  };
  static const categories = {
    'utilities': 'Bijli / Gas (بل)',
    'rent': 'Rent (کرایہ)',
    'operations': 'Shop running (چائے، پٹرول)',
    'other': 'Other (دیگر)',
  };

  Map<String, dynamic>? _ledger;
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  String _err(Object e) => e.toString().replaceAll('HttpException: ', '').replaceAll('Exception: ', '');

  void _snack(String msg, {bool error = false}) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      content: Text(msg),
      backgroundColor: error ? AppConstants.alertRed : AppConstants.deepEmerald,
    ));
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final data = await ApiClient().get('/cashbook/ledger');
      if (mounted) setState(() => _ledger = Map<String, dynamic>.from(data as Map));
    } catch (e) {
      if (mounted) setState(() => _error = _err(e));
    }
    if (mounted) setState(() => _loading = false);
  }

  Future<bool> _confirmOverride(String message) async {
    return await showDialog<bool>(
          context: context,
          builder: (ctx) => AlertDialog(
            title: const Text('Not enough balance'),
            content: Text('$message\n\nRecord it anyway?'),
            actions: [
              TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('CANCEL')),
              ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('RECORD ANYWAY')),
            ],
          ),
        ) ??
        false;
  }

  /// Posts to the server; if the wallet is short, asks the owner to override.
  Future<void> _postWithOverride(String path, Map<String, dynamic> body, String success,
      {bool queueOffline = false}) async {
    try {
      await ApiClient().post(path, body);
      _snack(success);
    } on SocketException {
      if (queueOffline) {
        await DatabaseHelper.instance.queueRecord('pending_expenses', body['client_id'] as String, jsonEncode(body));
        _snack('Saved offline — will sync when online');
      } else {
        _snack('This needs an internet connection.', error: true);
      }
    } catch (e) {
      final msg = _err(e);
      if (msg.contains('Insufficient balance') && body['override'] != true && await _confirmOverride(msg)) {
        await _postWithOverride(path, {...body, 'override': true}, success, queueOffline: queueOffline);
        return;
      }
      _snack(msg, error: true);
    }
    await _load();
  }

  Future<void> _addExpense() async {
    final amountCtrl = TextEditingController();
    final noteCtrl = TextEditingController();
    String category = 'utilities';
    String wallet = 'cash';
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setD) => AlertDialog(
          title: const Text('Add expense (خرچ)'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(controller: amountCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Amount (Rs.)')),
                const SizedBox(height: 8),
                DropdownButtonFormField<String>(
                  initialValue: category,
                  decoration: const InputDecoration(labelText: 'Category'),
                  items: categories.entries.map((e) => DropdownMenuItem(value: e.key, child: Text(e.value))).toList(),
                  onChanged: (v) => setD(() => category = v ?? category),
                ),
                DropdownButtonFormField<String>(
                  initialValue: wallet,
                  decoration: const InputDecoration(labelText: 'Paid from'),
                  items: wallets.map((w) => DropdownMenuItem(value: w, child: Text(walletLabels[w]!))).toList(),
                  onChanged: (v) => setD(() => wallet = v ?? wallet),
                ),
                TextField(controller: noteCtrl, decoration: const InputDecoration(labelText: 'Note')),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('CANCEL')),
            ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('SAVE')),
          ],
        ),
      ),
    );
    final amount = double.tryParse(amountCtrl.text.trim());
    if (ok != true || amount == null || amount <= 0) return;
    await _postWithOverride(
      '/cashbook/expenses',
      {
        'category': category,
        'amount': amount,
        'payment_method': wallet,
        'note': noteCtrl.text.trim().isEmpty ? categories[category]! : noteCtrl.text.trim(),
        'client_id': 'exp_${DateTime.now().microsecondsSinceEpoch}',
      },
      'Expense of Rs. ${amount.toStringAsFixed(0)} recorded',
      queueOffline: true,
    );
  }

  Future<void> _transfer() async {
    final amountCtrl = TextEditingController();
    String from = 'cash';
    String to = 'jazzcash';
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setD) => AlertDialog(
          title: const Text('Move money between wallets'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              DropdownButtonFormField<String>(
                initialValue: from,
                decoration: const InputDecoration(labelText: 'From'),
                items: wallets.map((w) => DropdownMenuItem(value: w, child: Text(walletLabels[w]!))).toList(),
                onChanged: (v) => setD(() => from = v ?? from),
              ),
              DropdownButtonFormField<String>(
                initialValue: to,
                decoration: const InputDecoration(labelText: 'To'),
                items: wallets.map((w) => DropdownMenuItem(value: w, child: Text(walletLabels[w]!))).toList(),
                onChanged: (v) => setD(() => to = v ?? to),
              ),
              TextField(controller: amountCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Amount (Rs.)')),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('CANCEL')),
            ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('MOVE')),
          ],
        ),
      ),
    );
    final amount = double.tryParse(amountCtrl.text.trim());
    if (ok != true || amount == null || amount <= 0) return;
    if (from == to) {
      _snack('Choose two different wallets.', error: true);
      return;
    }
    await _postWithOverride(
      '/cashbook/transfers',
      {'from_wallet': from, 'to_wallet': to, 'amount': amount},
      'Rs. ${amount.toStringAsFixed(0)} moved from ${walletLabels[from]} to ${walletLabels[to]}',
    );
  }

  @override
  Widget build(BuildContext context) {
    final balances = Map<String, dynamic>.from((_ledger?['wallet_balances'] as Map?) ?? {});
    final entries = (_ledger?['entries'] as List?) ?? const [];
    return Scaffold(
      backgroundColor: AppConstants.creamBg,
      appBar: AppBar(
        title: Text('Cash Book (کیش بک)', style: GoogleFonts.instrumentSerif(color: AppConstants.charcoal, fontSize: 24, fontWeight: FontWeight.bold)),
        backgroundColor: AppConstants.creamBg,
        elevation: 0,
        iconTheme: const IconThemeData(color: AppConstants.charcoal),
        actions: [IconButton(icon: const Icon(Icons.refresh), onPressed: _load)],
      ),
      floatingActionButton: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          FloatingActionButton.extended(
            heroTag: 'transfer',
            onPressed: _transfer,
            backgroundColor: AppConstants.surfaceWhite,
            icon: const Icon(Icons.swap_horiz, color: AppConstants.deepEmerald),
            label: const Text('TRANSFER', style: TextStyle(color: AppConstants.deepEmerald, fontWeight: FontWeight.bold)),
          ),
          const SizedBox(height: 10),
          FloatingActionButton.extended(
            heroTag: 'expense',
            onPressed: _addExpense,
            backgroundColor: AppConstants.deepEmerald,
            icon: const Icon(Icons.remove_circle_outline, color: Colors.white),
            label: const Text('ADD EXPENSE', style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold)),
          ),
        ],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator(color: AppConstants.deepEmerald))
          : _error != null
              ? Center(child: Padding(padding: const EdgeInsets.all(24), child: Text(_error!, textAlign: TextAlign.center)))
              : RefreshIndicator(
                  onRefresh: _load,
                  child: ListView(
                    padding: const EdgeInsets.fromLTRB(16, 8, 16, 140),
                    children: [
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: [
                          for (final w in [...wallets, if ((balances['nayapay'] ?? 0) != 0) 'nayapay'])
                            Container(
                              width: 160,
                              padding: const EdgeInsets.all(12),
                              decoration: BoxDecoration(
                                color: AppConstants.surfaceWhite,
                                borderRadius: BorderRadius.circular(14),
                                border: Border.all(color: AppConstants.softBorder),
                              ),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(walletLabels[w]!, style: const TextStyle(color: AppConstants.textMuted, fontSize: 12)),
                                  Text('Rs. ${((balances[w] ?? 0) as num).toStringAsFixed(0)}',
                                      style: GoogleFonts.inter(fontWeight: FontWeight.bold, fontSize: 18,
                                          color: ((balances[w] ?? 0) as num) < 0 ? AppConstants.alertRed : AppConstants.charcoal)),
                                ],
                              ),
                            ),
                        ],
                      ),
                      const SizedBox(height: 16),
                      Text('Entries', style: GoogleFonts.inter(fontWeight: FontWeight.bold, color: AppConstants.charcoal)),
                      const SizedBox(height: 8),
                      if (entries.isEmpty)
                        const Padding(padding: EdgeInsets.all(24), child: Center(child: Text('No entries yet.'))),
                      for (final e in entries)
                        Card(
                          elevation: 0,
                          color: AppConstants.surfaceWhite,
                          margin: const EdgeInsets.only(bottom: 6),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(12),
                            side: const BorderSide(color: AppConstants.softBorder),
                          ),
                          child: ListTile(
                            dense: true,
                            leading: Icon(
                              e['type'] == 'inflow' ? Icons.arrow_downward : Icons.arrow_upward,
                              color: e['type'] == 'inflow' ? AppConstants.deepEmerald : AppConstants.alertRed,
                            ),
                            title: Text(e['description'] ?? '', maxLines: 1, overflow: TextOverflow.ellipsis),
                            subtitle: Text(
                              '${walletLabels[e['payment_method']] ?? e['payment_method']} • ${e['category']} • '
                              '${(e['date'] ?? '').toString().replaceFirst('T', ' ').split('.').first}',
                              style: const TextStyle(fontSize: 11),
                            ),
                            trailing: Column(
                              mainAxisAlignment: MainAxisAlignment.center,
                              crossAxisAlignment: CrossAxisAlignment.end,
                              children: [
                                Text('${e['type'] == 'inflow' ? '+' : '-'}Rs. ${(e['amount'] as num).toStringAsFixed(0)}',
                                    style: TextStyle(
                                        fontWeight: FontWeight.bold,
                                        color: e['type'] == 'inflow' ? AppConstants.deepEmerald : AppConstants.alertRed)),
                                Text('Bal ${(e['running_balance'] as num).toStringAsFixed(0)}',
                                    style: const TextStyle(fontSize: 10, color: AppConstants.textMuted)),
                              ],
                            ),
                          ),
                        ),
                    ],
                  ),
                ),
    );
  }
}
