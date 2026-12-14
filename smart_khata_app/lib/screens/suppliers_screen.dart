import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import '../core/api_client.dart';
import '../core/constants.dart';
import '../core/stock_rules.dart';

/// Suppliers & purchases (SRS UC-02, FR-02): suppliers with what is owed to
/// them, recording deliveries (stock + buying price + cash book) and paying
/// suppliers. Owner only; needs a connection (SRS Table 4.17).
class SuppliersScreen extends StatefulWidget {
  const SuppliersScreen({super.key});

  @override
  State<SuppliersScreen> createState() => _SuppliersScreenState();
}

class _SuppliersScreenState extends State<SuppliersScreen> {
  static const wallets = ['cash', 'jazzcash', 'easypaisa', 'bank'];
  List<Map<String, dynamic>> _suppliers = [];
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  String _err(Object e) => e.toString().replaceAll(RegExp(r'\w*Exception: '), '');

  void _snack(String msg, {bool error = false}) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      content: Text(msg),
      backgroundColor: error ? AppConstants.alertRed : AppConstants.deepEmerald,
    ));
  }

  Future<void> _load() async {
    setState(() => _loading = true);
    try {
      final data = await ApiClient().get('/suppliers');
      if (mounted && data is List) {
        setState(() => _suppliers = data.map((e) => Map<String, dynamic>.from(e as Map)).toList());
      }
    } catch (e) {
      _snack(_err(e), error: true);
    }
    if (mounted) setState(() => _loading = false);
  }

  Future<void> _addSupplier() async {
    final name = TextEditingController();
    final phone = TextEditingController();
    final address = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Add supplier (سپلائر)'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          TextField(controller: name, decoration: const InputDecoration(labelText: 'Name')),
          TextField(controller: phone, keyboardType: TextInputType.phone, decoration: const InputDecoration(labelText: 'Phone')),
          TextField(controller: address, decoration: const InputDecoration(labelText: 'Address')),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('CANCEL')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('SAVE')),
        ],
      ),
    );
    if (ok != true || name.text.trim().isEmpty) return;
    try {
      await ApiClient().post('/suppliers', {'name': name.text.trim(), 'phone': phone.text.trim(), 'address': address.text.trim()});
      _snack('${name.text.trim()} added');
    } catch (e) {
      _snack(_err(e), error: true);
    }
    _load();
  }

  Future<void> _recordPurchase(Map<String, dynamic> sup) async {
    List<Map<String, dynamic>> products = [];
    try {
      final data = await ApiClient().get('/products');
      if (data is List) products = data.map((e) => Map<String, dynamic>.from(e as Map)).toList();
    } catch (e) {
      _snack(_err(e), error: true);
      return;
    }
    if (products.isEmpty) {
      _snack('Add products first (Inventory).', error: true);
      return;
    }
    if (!mounted) return;
    final lines = <Map<String, dynamic>>[];
    final paid = TextEditingController(text: '0');
    String wallet = 'cash';
    String? productId = products.first['id'];
    final qty = TextEditingController();
    final cost = TextEditingController(text: '${products.first['buying_price'] ?? ''}');

    double total() => lines.fold(0.0, (a, l) => a + (l['quantity'] as double) * (l['unit_cost'] as double));
    String nameOf(String id) => (products.firstWhere((p) => p['id'] == id, orElse: () => {'name': id})['name']).toString();

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setD) => AlertDialog(
          title: Text('Delivery from ${sup['name']}'),
          content: SizedBox(
            width: 420,
            child: SingleChildScrollView(
              child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
                DropdownButtonFormField<String>(
                  initialValue: productId,
                  isExpanded: true,
                  decoration: const InputDecoration(labelText: 'Product'),
                  items: products.map((p) => DropdownMenuItem(value: p['id'] as String, child: Text('${p['name']} (stock ${formatQty((p['current_stock'] as num?) ?? 0)})'))).toList(),
                  onChanged: (v) => setD(() {
                    productId = v;
                    cost.text = '${products.firstWhere((p) => p['id'] == v)['buying_price'] ?? ''}';
                  }),
                ),
                Row(children: [
                  Expanded(child: TextField(controller: qty, keyboardType: const TextInputType.numberWithOptions(decimal: true), decoration: const InputDecoration(labelText: 'Quantity'))),
                  const SizedBox(width: 8),
                  Expanded(child: TextField(controller: cost, keyboardType: const TextInputType.numberWithOptions(decimal: true), decoration: const InputDecoration(labelText: 'Unit cost (Rs.)'))),
                  IconButton(
                    tooltip: 'Add line',
                    icon: const Icon(Icons.add_circle, color: AppConstants.deepEmerald),
                    onPressed: () {
                      final q = double.tryParse(qty.text.trim());
                      final c = double.tryParse(cost.text.trim());
                      if (productId == null || q == null || q <= 0 || c == null || c < 0) return;
                      setD(() {
                        lines.add({'product_id': productId, 'quantity': q, 'unit_cost': c});
                        qty.clear();
                      });
                    },
                  ),
                ]),
                const SizedBox(height: 8),
                for (final l in lines)
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    title: Text('${nameOf(l['product_id'])} × ${l['quantity']}'),
                    subtitle: Text('Rs. ${l['unit_cost']} each'),
                    trailing: IconButton(icon: const Icon(Icons.close), onPressed: () => setD(() => lines.remove(l))),
                  ),
                if (lines.isNotEmpty) Text('Total: Rs. ${total().toStringAsFixed(0)}', style: const TextStyle(fontWeight: FontWeight.bold)),
                const SizedBox(height: 8),
                TextField(controller: paid, keyboardType: const TextInputType.numberWithOptions(decimal: true), decoration: const InputDecoration(labelText: 'Paid now (Rs.) — rest is owed')),
                DropdownButtonFormField<String>(
                  initialValue: wallet,
                  decoration: const InputDecoration(labelText: 'Paid from'),
                  items: wallets.map((w) => DropdownMenuItem(value: w, child: Text(w.toUpperCase()))).toList(),
                  onChanged: (v) => setD(() => wallet = v ?? wallet),
                ),
              ]),
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('CANCEL')),
            ElevatedButton(onPressed: lines.isEmpty ? null : () => Navigator.pop(ctx, true), child: const Text('SAVE DELIVERY')),
          ],
        ),
      ),
    );
    if (ok != true) return;
    try {
      await ApiClient().post('/suppliers/purchase-orders', {
        'supplier_id': sup['id'],
        'line_items': lines,
        'amount_paid_now': double.tryParse(paid.text.trim()) ?? 0.0,
        'wallet': wallet,
      });
      _snack('Delivery saved: stock and supplier balance updated');
    } catch (e) {
      _snack(_err(e), error: true);
    }
    _load();
  }

  Future<void> _paySupplier(Map<String, dynamic> sup) async {
    final amount = TextEditingController();
    String wallet = 'cash';
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setD) => AlertDialog(
          title: Text('Pay ${sup['name']}'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            Text('Owed: Rs. ${(sup['balance_owed'] as num).toStringAsFixed(0)}'),
            TextField(controller: amount, keyboardType: const TextInputType.numberWithOptions(decimal: true), decoration: const InputDecoration(labelText: 'Amount (Rs.)')),
            DropdownButtonFormField<String>(
              initialValue: wallet,
              decoration: const InputDecoration(labelText: 'Paid from'),
              items: wallets.map((w) => DropdownMenuItem(value: w, child: Text(w.toUpperCase()))).toList(),
              onChanged: (v) => setD(() => wallet = v ?? wallet),
            ),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('CANCEL')),
            ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('PAY')),
          ],
        ),
      ),
    );
    final a = double.tryParse(amount.text.trim());
    if (ok != true || a == null || a <= 0) return;
    try {
      await ApiClient().post('/suppliers/${sup['id']}/payments', {
        'amount': a,
        'wallet': wallet,
        'client_id': 'sp_${DateTime.now().microsecondsSinceEpoch}',
      });
      _snack('Rs. ${a.toStringAsFixed(0)} paid to ${sup['name']}');
    } catch (e) {
      _snack(_err(e), error: true);
    }
    _load();
  }

  Future<void> _history(Map<String, dynamic> sup) async {
    List rows = [];
    try {
      rows = await ApiClient().get('/suppliers/${sup['id']}/history') as List;
    } catch (e) {
      _snack(_err(e), error: true);
      return;
    }
    if (!mounted) return;
    showModalBottomSheet(
      context: context,
      builder: (ctx) => SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Text('${sup['name']} — history', style: GoogleFonts.inter(fontWeight: FontWeight.bold, fontSize: 16)),
            const SizedBox(height: 8),
            if (rows.isEmpty) const Text('No purchases or payments yet.'),
            for (final r in rows)
              ListTile(
                dense: true,
                leading: Icon(r['type'] == 'purchase' ? Icons.local_shipping : Icons.payments,
                    color: r['type'] == 'purchase' ? AppConstants.mutedTerracotta : AppConstants.deepEmerald),
                title: Text(r['type'] == 'purchase'
                    ? 'Delivery Rs. ${(r['amount'] as num).toStringAsFixed(0)} (paid ${(r['paid'] as num).toStringAsFixed(0)})'
                    : 'Payment Rs. ${(r['amount'] as num).toStringAsFixed(0)} (${r['wallet']})'),
                subtitle: Text((r['date'] ?? '').toString().replaceFirst('T', ' ').split('.').first),
              ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final owed = _suppliers.fold<double>(0, (a, s) => a + ((s['balance_owed'] ?? 0) as num).toDouble());
    return Scaffold(
      backgroundColor: AppConstants.creamBg,
      appBar: AppBar(
        title: Text('Suppliers (سپلائرز)', style: GoogleFonts.instrumentSerif(color: AppConstants.charcoal, fontSize: 24, fontWeight: FontWeight.bold)),
        backgroundColor: AppConstants.creamBg,
        elevation: 0,
        iconTheme: const IconThemeData(color: AppConstants.charcoal),
        actions: [IconButton(icon: const Icon(Icons.refresh), onPressed: _load)],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _addSupplier,
        backgroundColor: AppConstants.deepEmerald,
        icon: const Icon(Icons.add_business, color: Colors.white),
        label: const Text('ADD SUPPLIER', style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold)),
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator(color: AppConstants.deepEmerald))
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 100),
                children: [
                  Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      color: AppConstants.surfaceWhite,
                      borderRadius: BorderRadius.circular(14),
                      border: Border.all(color: AppConstants.softBorder),
                    ),
                    child: Text('Total owed to suppliers: Rs. ${owed.toStringAsFixed(0)}',
                        style: GoogleFonts.inter(fontWeight: FontWeight.bold, color: AppConstants.mutedTerracotta)),
                  ),
                  const SizedBox(height: 10),
                  if (_suppliers.isEmpty) const Padding(padding: EdgeInsets.all(24), child: Center(child: Text('No suppliers yet. Tap ADD SUPPLIER.'))),
                  for (final s in _suppliers)
                    Card(
                      elevation: 0,
                      color: AppConstants.surfaceWhite,
                      margin: const EdgeInsets.only(bottom: 8),
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14), side: const BorderSide(color: AppConstants.softBorder)),
                      child: Padding(
                        padding: const EdgeInsets.all(12),
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Row(children: [
                            Expanded(child: Text(s['name'] ?? '', style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16))),
                            Text('Owed Rs. ${((s['balance_owed'] ?? 0) as num).toStringAsFixed(0)}',
                                style: const TextStyle(fontWeight: FontWeight.bold, color: AppConstants.alertRed)),
                          ]),
                          Text('Bought Rs. ${((s['total_purchased'] ?? 0) as num).toStringAsFixed(0)} • Paid Rs. ${((s['total_paid'] ?? 0) as num).toStringAsFixed(0)} • ${s['phone'] ?? ''}',
                              style: const TextStyle(fontSize: 12, color: AppConstants.textMuted)),
                          const SizedBox(height: 8),
                          Wrap(spacing: 8, children: [
                            OutlinedButton.icon(onPressed: () => _recordPurchase(s), icon: const Icon(Icons.local_shipping, size: 16), label: const Text('Delivery')),
                            OutlinedButton.icon(
                                onPressed: ((s['balance_owed'] ?? 0) as num) > 0 ? () => _paySupplier(s) : null,
                                icon: const Icon(Icons.payments, size: 16),
                                label: const Text('Pay')),
                            TextButton(onPressed: () => _history(s), child: const Text('History')),
                          ]),
                        ]),
                      ),
                    ),
                ],
              ),
            ),
    );
  }
}
