import 'dart:async';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../core/api_client.dart';
import '../core/constants.dart';
import '../core/open_bills.dart';
import '../core/pos_cart.dart';
import '../core/speech_engine.dart';
import '../core/voice_reply.dart';
import '../models/product.dart';
import '../models/customer.dart';
import '../core/database_helper.dart';
import '../core/receipt_helper.dart';
import '../core/stock_rules.dart';
import 'pos_bill_tabs.dart';
import 'pos_cart_panel.dart';

/// New Sale (POS): a cart for each customer at the counter, built item by item by touch or by voice, changed or
/// trimmed as they go, and saved as one order only when it is confirmed at checkout. Several bills can be open at once
/// (OpenBills); everything on the screen, voice included, works on the one whose tab is selected.
class PosScreen extends StatefulWidget {
  const PosScreen({super.key});

  @override
  State<PosScreen> createState() => _PosScreenState();
}

class _PosScreenState extends State<PosScreen> {
  List<Product> _availableProducts = [];
  List<Customer> _customers = [];
  final OpenBills _bills = OpenBills();
  String? _billsKey; // where this user's open bills are kept on the phone; null until read
  PosCart get _cart => _bills.current.cart;
  final TextEditingController _searchController = TextEditingController();
  final TextEditingController _walkInController = TextEditingController();
  final TextEditingController _paidNowController = TextEditingController();
  final TextEditingController _discountController = TextEditingController();
  bool _isOwner = false; // only the owner sees balances and can go past a credit limit

  PayMode get _payMode => _bills.current.mode;
  set _payMode(PayMode m) => _bills.current.mode = m;
  String get _wallet => _bills.current.wallet;
  set _wallet(String w) => _bills.current.wallet = w;
  Customer? get _selectedCustomer => _bills.current.customer; // null: walk-in (one-time) customer
  set _selectedCustomer(Customer? c) => _bills.current.customer = c;
  bool _isSubmitting = false;

  // Voice
  SpeechEngine? _speech; // Whisper on the phone, or the phone's recogniser (chosen on the voice screen)
  final FlutterTts _tts = FlutterTts();
  bool _speechReady = false;
  bool _speechStarting = false;
  bool _listening = false;
  bool _voiceBusy = false;
  bool _english = false;
  String _heard = '';
  String? _voiceReply;
  bool _voiceOk = true;
  Timer? _silenceTimer;
  void Function(String)? _onHeard;
  StateSetter? _sheetSetState; // the checkout sheet, while it is open
  // Hands-free: after one tap the mic listens again after each reply, until "bas" and "haan", a tap on stop, or
  // silence.
  bool _handsFree = false;
  int _confirmTries = 0;
  // "Did you mean ...?" / "Which one?": the products a spoken word may mean, shown as buttons. The owner can let
  // the app remember the word as one of the picked product's names (22 Dec 2026).
  List<Map<String, dynamic>> _choices = [];
  String? _choiceWord;
  String? _choiceText;
  bool _rememberChoice = false;

  @override
  void initState() {
    super.initState();
    _loadData();
    SharedPreferences.getInstance().then((p) {
      if (!mounted) return;
      _isOwner = (p.getString(AppConstants.userRoleKey) ?? 'employee') == 'owner';
      // Bills left open come back. Kept per shop and user; logging out clears them with everything else.
      _keepTexts();
      final key = 'open_bills_${p.getString(AppConstants.storeNameKey) ?? ''}_${p.getString(AppConstants.userNameKey) ?? ''}';
      _bills
        ..restore(p.getString(key))
        ..refresh(products: _availableProducts, customers: _customers);
      _billsKey = key;
      _showTexts();
      setState(() {});
    });
    _tts.awaitSpeakCompletion(true).catchError((_) => null); // so the mic opens only after the reply is spoken
  }

  @override
  void dispose() {
    _silenceTimer?.cancel();
    _speech?.dispose();
    _tts.stop();
    _searchController.dispose();
    _walkInController.dispose();
    _paidNowController.dispose();
    _discountController.dispose();
    super.dispose();
  }

  List<Product> get _filteredProducts {
    final query = _searchController.text.trim().toLowerCase();
    if (query.isEmpty) return _availableProducts;
    return _availableProducts.where((p) {
      final name = p.name.toLowerCase();
      final urdu = (p.urduName ?? '').toLowerCase();
      final cat = p.category.toLowerCase();
      final id = p.id.toLowerCase();
      return name.contains(query) || urdu.contains(query) || cat.contains(query) || id.contains(query);
    }).toList();
  }

  Future<void> _loadData() async {
    // 1. Immediately load local SQLite cache (zero latency offline support)
    try {
      final cachedProds = await DatabaseHelper.instance.getCachedProducts();
      final cachedCusts = await DatabaseHelper.instance.getCachedCustomers();
      if ((cachedProds.isNotEmpty || cachedCusts.isNotEmpty) && mounted) {
        setState(() {
          if (cachedProds.isNotEmpty) _availableProducts = cachedProds;
          if (cachedCusts.isNotEmpty) _customers = cachedCusts;
          _bills.refresh(products: cachedProds, customers: cachedCusts);
        });
      }
    } catch (_) {}

    // 2. Fetch live updates from API and refresh SQLite cache
    try {
      final client = ApiClient();
      final pData = await client.get('/products');
      final cData = await client.get('/customers');
      if (pData is List && cData is List) {
        final prods = pData.map((p) => Product.fromJson(p)).toList();
        final custs = cData.map((c) => Customer.fromJson(c)).toList();
        if (!mounted) return;
        setState(() {
          _availableProducts = prods;
          _customers = custs;
          // Keep every bill's lines pointing at the fresh products (new stock and prices)
          _bills.refresh(products: prods, customers: custs);
        });
        await DatabaseHelper.instance.saveProducts(prods);
        await DatabaseHelper.instance.saveCustomers(custs);
      }
    } catch (e) {
      // Offline fallback: cached data is already active
    }
  }

  double get _paidNow => double.tryParse(_paidNowController.text.trim().replaceAll(',', '')) ?? 0.0;
  double get _discount => double.tryParse(_discountController.text.trim().replaceAll(',', '')) ?? 0.0;

  String? get _problem => checkoutProblem(
      cart: _cart, mode: _payMode, customer: _selectedCustomer, discount: _discount, paidNow: _paidNow, isOwner: _isOwner);

  String get _customerLabel {
    if (_selectedCustomer != null) return _selectedCustomer!.name;
    final n = walkInName(_walkInController.text);
    return n == null ? 'Walk-in' : '$n (walk-in)';
  }

  void _refresh() {
    _keepBills();
    setState(() {});
    _sheetSetState?.call(() {});
  }

  // ── Open bills ─────────────────────────────────────────────────────────────
  /// The text fields belong to the bill on the screen: read them into it, and show its own when it changes.
  void _keepTexts() => _bills.current
    ..walkIn = _walkInController.text
    ..discount = _discountController.text
    ..paidNow = _paidNowController.text;

  void _showTexts() {
    _walkInController.text = _bills.current.walkIn;
    _discountController.text = _bills.current.discount;
    _paidNowController.text = _bills.current.paidNow;
  }

  /// Keeps the open bills on the phone, so leaving the screen or closing the app does not lose them.
  void _keepBills() {
    _keepTexts();
    final key = _billsKey;
    if (key == null) return; // the kept ones are not read yet: do not write over them
    final text = _bills.encode();
    SharedPreferences.getInstance().then((p) => p.setString(key, text));
  }

  /// A voice command or a sale in progress belongs to the bill on the screen: no switching until it is done.
  bool get _billsLocked => _voiceBusy || _isSubmitting;

  void _changeBill(void Function() change) {
    if (_billsLocked) return;
    if (_listening) _stopListening(send: false);
    _tts.stop();
    _keepTexts();
    change();
    _showTexts();
    _handsFree = false;
    _voiceReply = null;
    _heard = '';
    _choices = [];
    _refresh();
  }

  void _newBill() {
    _keepTexts();
    String? problem;
    _changeBill(() => problem = _bills.startNew());
    if (problem != null) _toast(problem!, error: false);
  }

  void _toast(String msg, {bool error = true}) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(
        content: Text(error ? '⚠️ $msg' : msg),
        backgroundColor: error ? AppConstants.alertRed : AppConstants.deepEmerald,
      ));
  }

  void _addToCart(Product p, double qty) {
    if (_isSubmitting) return; // this bill is being saved: an item added now would be lost
    final problem = _cart.add(p, qty);
    if (problem != null) {
      _toast(problem);
      return;
    }
    _refresh();
    final note = _bills.sharedStockNote(p);
    if (note != null) _toast(note, error: false);
  }

  /// Asks for an exact quantity (2.5 kg, 12 eggs). Returns null when cancelled.
  Future<double?> _askQuantity(Product p, {double? initial, String? title}) async {
    final ctrl = TextEditingController(text: initial == null ? '' : formatQty(initial));
    final result = await showDialog<double>(
      context: context,
      builder: (ctx) {
        void done() {
          final v = double.tryParse(ctrl.text.trim().replaceAll(',', '.'));
          if (v != null && v >= 0) Navigator.pop(ctx, v);
        }

        return AlertDialog(
          backgroundColor: AppConstants.surfaceWhite,
          title: Text(title ?? p.name, style: const TextStyle(color: AppConstants.charcoal, fontSize: 18)),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('Rs. ${formatQty(p.sellingPrice)} per ${p.unit} • Stock ${formatQty(p.currentStock)} ${p.unit}',
                  style: const TextStyle(color: AppConstants.textMuted, fontSize: 13)),
              const SizedBox(height: 12),
              TextField(
                key: const Key('qty_field'),
                controller: ctrl,
                autofocus: true,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.,]'))],
                decoration: InputDecoration(
                  labelText: 'Quantity (${p.unit}) / مقدار',
                  border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
                ),
                onSubmitted: (_) => done(),
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
            ElevatedButton(
              style: ElevatedButton.styleFrom(backgroundColor: AppConstants.deepEmerald),
              onPressed: done,
              child: const Text('OK', style: TextStyle(color: Colors.white)),
            ),
          ],
        );
      },
    );
    ctrl.dispose();
    return result;
  }

  Future<void> _editLine(CartLine line) async {
    final q = await _askQuantity(line.product, initial: line.quantity, title: 'Change ${line.product.name}');
    if (q == null) return;
    final problem = _cart.setQuantity(line.product, q);
    if (problem != null) _toast(problem);
    _refresh();
  }

  Future<void> _clearCart() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(_bills.length > 1
            ? 'Cancel the bill for ${_bills.current.label}? / یہ بل ختم کریں؟'
            : 'Clear the cart? / کارٹ خالی کریں؟'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('No')),
          TextButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Clear', style: TextStyle(color: AppConstants.alertRed))),
        ],
      ),
    );
    if (ok == true) {
      // With other bills waiting, the whole bill goes; with none, only its items (as before)
      _changeBill(() => _bills.length > 1 ? _bills.close(_bills.current) : _cart.clear());
    }
  }

  // ── Customer ───────────────────────────────────────────────────────────────
  Future<void> _pickCustomer() async {
    final picked = await showModalBottomSheet<Object>(
      context: context,
      isScrollControlled: true,
      backgroundColor: AppConstants.surfaceWhite,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(24))),
      builder: (ctx) {
        var query = '';
        return StatefulBuilder(builder: (ctx, setSheet) {
          final list = _customers
              .where((c) => query.isEmpty || c.name.toLowerCase().contains(query) || c.phone.contains(query))
              .toList();
          return SafeArea(
            child: SizedBox(
              height: MediaQuery.of(ctx).size.height * 0.7,
              child: Column(
                children: [
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 16, 16, 8),
                    child: TextField(
                      decoration: InputDecoration(
                        hintText: 'Search customer / کسٹمر تلاش کریں',
                        prefixIcon: const Icon(Icons.search),
                        border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
                      ),
                      onChanged: (v) => setSheet(() => query = v.trim().toLowerCase()),
                    ),
                  ),
                  ListTile(
                    key: const Key('pick_walk_in'),
                    leading: const Icon(Icons.directions_walk, color: AppConstants.deepEmerald),
                    title: const Text('Walk-in / one-time customer'),
                    subtitle: const Text('Not in the customer list • pays in full / واک اِن کسٹمر'),
                    onTap: () => Navigator.pop(ctx, 'walk_in'),
                  ),
                  ListTile(
                    leading: const Icon(Icons.person_add_alt_1, color: AppConstants.deepEmerald),
                    title: const Text('Add new customer / نیا کسٹمر'),
                    onTap: () => Navigator.pop(ctx, 'add'),
                  ),
                  const Divider(height: 1),
                  Expanded(
                    child: ListView.builder(
                      itemCount: list.length,
                      itemBuilder: (_, i) {
                        final c = list[i];
                        return ListTile(
                          title: Text(c.name),
                          subtitle: Text(_isOwner ? '${c.phone} • Due Rs. ${formatQty(c.balanceDue)}' : c.phone),
                          trailing: _selectedCustomer?.id == c.id ? const Icon(Icons.check, color: AppConstants.deepEmerald) : null,
                          onTap: () => Navigator.pop(ctx, c),
                        );
                      },
                    ),
                  ),
                ],
              ),
            ),
          );
        });
      },
    );
    if (picked == 'walk_in') {
      _selectedCustomer = null;
    } else if (picked == 'add') {
      await _addCustomer();
    } else if (picked is Customer) {
      _selectedCustomer = picked;
    }
    _refresh();
  }

  /// A walk-in customer who wants credit becomes a real customer first (a khata needs one).
  Future<void> _addCustomer({String? name, String? phone}) async {
    final nameCtrl = TextEditingController(text: name ?? walkInName(_walkInController.text) ?? '');
    final phoneCtrl = TextEditingController(text: phone ?? '');
    final created = await showDialog<Customer>(
      context: context,
      builder: (ctx) {
        var saving = false;
        String? error;
        return StatefulBuilder(builder: (ctx, setDialog) {
          return AlertDialog(
            backgroundColor: AppConstants.surfaceWhite,
            title: const Text('Add customer / نیا کسٹمر'),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(controller: nameCtrl, decoration: const InputDecoration(labelText: 'Name / نام')),
                TextField(
                  controller: phoneCtrl,
                  keyboardType: TextInputType.phone,
                  decoration: const InputDecoration(labelText: 'Phone / فون (optional)'),
                ),
                if (error != null)
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text(error!, style: const TextStyle(color: AppConstants.alertRed, fontSize: 12)),
                  ),
              ],
            ),
            actions: [
              TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
              ElevatedButton(
                style: ElevatedButton.styleFrom(backgroundColor: AppConstants.deepEmerald),
                onPressed: saving
                    ? null
                    : () async {
                        final name = nameCtrl.text.trim();
                        if (name.isEmpty) {
                          setDialog(() => error = 'Enter the name.');
                          return;
                        }
                        setDialog(() => saving = true);
                        try {
                          final res = await ApiClient().post('/customers', {
                            'name': name,
                            'phone': phoneCtrl.text.trim(),
                            'address': '',
                            'type': 'regular',
                            'opening_balance': 0.0,
                          });
                          if (ctx.mounted) Navigator.pop(ctx, Customer.fromJson(Map<String, dynamic>.from(res as Map)));
                        } catch (e) {
                          setDialog(() {
                            saving = false;
                            error = 'Could not add the customer (a connection is needed): ${voiceErrorText(e)}';
                          });
                        }
                      },
                child: const Text('Add', style: TextStyle(color: Colors.white)),
              ),
            ],
          );
        });
      },
    );
    nameCtrl.dispose();
    phoneCtrl.dispose();
    if (created != null) {
      _customers = [..._customers, created];
      _selectedCustomer = created;
      _refresh(); // the checkout sheet, if open, now shows the customer and allows credit
      _toast('✅ ${created.name} added as a customer', error: false);
      _loadData();
    }
  }

  // ── Checkout ───────────────────────────────────────────────────────────────
  Future<void> _openCheckout() async {
    if (_cart.isEmpty) {
      _toast('Cart is empty. Add products first.');
      return;
    }
    if (_sheetSetState != null) {  // already open ("bas" said again at checkout)
      _refresh();
      return;
    }
    await showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: AppConstants.surfaceWhite,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(24))),
      builder: (ctx) => StatefulBuilder(builder: (ctx, setSheet) {
        _sheetSetState = setSheet;
        return Padding(
          padding: EdgeInsets.only(bottom: MediaQuery.of(ctx).viewInsets.bottom),
          child: SafeArea(child: SingleChildScrollView(padding: const EdgeInsets.all(20), child: _checkoutBody(ctx))),
        );
      }),
    );
    _sheetSetState = null;
    if (_listening) _stopListening(send: false);
  }

  Widget _checkoutBody(BuildContext ctx) {
    final walkIn = _selectedCustomer == null;
    final problem = _problem;
    final text = readBack(cart: _cart, mode: _payMode, wallet: _wallet, customer: _selectedCustomer,
        walkIn: _walkInController.text, discount: _discount, paidNow: _paidNow);
    final total = (_cart.subtotal - _discount).clamp(0.0, double.infinity);
    final overLimit = overCreditLimit(_selectedCustomer,
        khataAmount(cart: _cart, mode: _payMode, discount: _discount, paidNow: _paidNow));
    Widget chip(String label, PayMode m) => ChoiceChip(
          key: Key('pay_${m.name}'),
          label: Text(label),
          selected: _payMode == m,
          selectedColor: AppConstants.softGreenChip,
          onSelected: (_) => setState(() {
            _payMode = m;
            _keepBills();
            _sheetSetState?.call(() {});
          }),
        );
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('Checkout / بل کی تصدیق',
            style: GoogleFonts.instrumentSerif(color: AppConstants.charcoal, fontSize: 24, fontWeight: FontWeight.bold)),
        const SizedBox(height: 8),
        // The whole cart, read back once before it is saved
        Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
              color: AppConstants.creamBg, borderRadius: BorderRadius.circular(12), border: Border.all(color: AppConstants.softBorder)),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              for (final l in _cart.lines)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 2),
                  child: Row(children: [
                    Expanded(child: Text('${formatQty(l.quantity)} ${l.product.unit}  ${l.product.name}')),
                    Text('Rs. ${formatQty(l.lineTotal)}', style: const TextStyle(fontWeight: FontWeight.w600)),
                  ]),
                ),
              const Divider(),
              Row(children: [
                const Expanded(child: Text('Discount / رعایت')),
                SizedBox(
                  width: 110,
                  child: TextField(
                    key: const Key('discount'),
                    controller: _discountController,
                    keyboardType: const TextInputType.numberWithOptions(decimal: true),
                    inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.,]'))],
                    textAlign: TextAlign.end,
                    onChanged: (_) => _refresh(),
                    decoration: const InputDecoration(isDense: true, prefixText: 'Rs. ', hintText: '0'),
                  ),
                ),
              ]),
              const SizedBox(height: 6),
              Row(children: [
                const Expanded(child: Text('Total', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16))),
                Text('Rs. ${formatQty(total)}',
                    key: const Key('checkout_total'),
                    style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16, color: AppConstants.mutedTerracotta)),
              ]),
            ],
          ),
        ),
        const SizedBox(height: 12),
        Row(children: [
          const Icon(Icons.person_outline, color: AppConstants.deepEmerald),
          const SizedBox(width: 6),
          Expanded(
            child: Text(walkIn ? 'Walk-in (one-time) customer' : _selectedCustomer!.name,
                style: const TextStyle(fontWeight: FontWeight.bold)),
          ),
          TextButton(onPressed: _pickCustomer, child: const Text('Change')),
        ]),
        if (walkIn)
          TextField(
            key: const Key('walk_in_name'),
            controller: _walkInController,
            onChanged: (_) => _refresh(),
            decoration: InputDecoration(
              labelText: 'Name (optional) / نام (اختیاری)',
              isDense: true,
              border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
            ),
          ),
        const SizedBox(height: 12),
        Wrap(spacing: 8, children: [
          chip('Paid in full', PayMode.full),
          chip('Credit (Khata)', PayMode.credit),
          chip('Partial', PayMode.partial),
        ]),
        if (_payMode != PayMode.credit)
          Row(children: [
            const Text('Paid by: '),
            DropdownButton<String>(
              value: _wallet,
              items: [for (final w in posWallets) DropdownMenuItem(value: w, child: Text(w.toUpperCase()))],
              onChanged: (w) => setState(() {
                _wallet = w ?? 'cash';
                _keepBills();
                _sheetSetState?.call(() {});
              }),
            ),
          ]),
        if (_payMode == PayMode.partial)
          TextField(
            key: const Key('paid_now'),
            controller: _paidNowController,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            onChanged: (_) => _refresh(),
            decoration: InputDecoration(
              labelText: 'Paid now (Rs.) / ابھی ادا',
              isDense: true,
              border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
            ),
          ),
        if (walkIn && _payMode != PayMode.full) ...[
          const SizedBox(height: 10),
          Container(
            key: const Key('walk_in_warning'),
            padding: const EdgeInsets.all(10),
            decoration: BoxDecoration(color: AppConstants.softRedChip, borderRadius: BorderRadius.circular(10)),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const Text(walkInMustPayInFull, style: TextStyle(color: AppConstants.alertRed, fontSize: 12)),
              TextButton.icon(
                onPressed: () => _addCustomer(),
                icon: const Icon(Icons.person_add_alt_1, size: 18),
                label: const Text('Add as customer / کسٹمر بنائیں'),
              ),
            ]),
          ),
        ],
        if (overLimit != null && _isOwner)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text(
                '⚠️ ${_selectedCustomer!.name}\'s khata goes to Rs. ${formatQty(overLimit)}, past the credit limit of '
                'Rs. ${formatQty(_selectedCustomer!.creditLimit)}.',
                key: const Key('over_limit'),
                style: const TextStyle(color: AppConstants.mutedTerracotta, fontSize: 12)),
          ),
        if (_voiceReply != null && _voiceReply!.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text(_voiceReply!, style: TextStyle(color: _voiceOk ? AppConstants.deepEmerald : AppConstants.alertRed, fontSize: 12)),
          ),
        const SizedBox(height: 10),
        Text(text, style: const TextStyle(color: AppConstants.textMuted, fontSize: 12)),
        const SizedBox(height: 12),
        Row(children: [
          IconButton.filledTonal(
            tooltip: 'Say "haan" to confirm',
            icon: Icon(_listening ? Icons.stop : Icons.mic),
            onPressed: () => _listening ? _stopListening() : _listen(_confirmByVoice),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: SizedBox(
              height: 52,
              child: ElevatedButton(
                key: const Key('confirm_sale'),
                onPressed: _isSubmitting || problem != null
                    ? null
                    : () {
                        Navigator.pop(ctx);
                        _completeSale();
                      },
                style: ElevatedButton.styleFrom(
                  backgroundColor: AppConstants.deepEmerald,
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                ),
                child: const Text('CONFIRM & COMPLETE SALE',
                    style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold, letterSpacing: 0.5)),
              ),
            ),
          ),
        ]),
        if (problem != null && !(walkIn && _payMode != PayMode.full))
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Text(problem, style: const TextStyle(color: AppConstants.alertRed, fontSize: 12)),
          ),
      ],
    );
  }

  /// At checkout: "haan" saves the sale, "nahi" goes back to the cart, and anything else ("50 rupay discount",
  /// "jazzcash se", "cheeni hata do") is a command for the cart.
  Future<void> _confirmByVoice(String text) async {
    switch (classifyConfirmReply(text)) {
      case ConfirmReply.confirm:
        final problem = _problem;
        if (problem != null) {
          setState(() {
            _voiceReply = problem;
            _voiceOk = false;
          });
          _refresh();
          await _say(problem);
          _listenAgain();
          return;
        }
        if (_sheetSetState != null) {
          Navigator.of(context).pop();
          _completeSale();
        }
      case ConfirmReply.cancel:
        if (_sheetSetState != null) Navigator.of(context).pop();
        await _say('ٹھیک ہے، کارٹ ویسا ہی ہے۔ اگلی چیز بولیں۔');
        _listenAgain();
      case ConfirmReply.newCommand:
        await _sendCartCommand(text);
    }
  }

  /// Hands-free: opens the mic again for the next command (the checkout's "haan" while it is open).
  Future<void> _listenAgain() async {
    if (!_handsFree || !mounted || _listening || _isSubmitting) return;
    if (_sheetSetState != null && ++_confirmTries > 3) {
      setState(() => _handsFree = false);
      return;
    }
    await Future.delayed(const Duration(milliseconds: 250));
    if (!_handsFree || !mounted || _listening) return;
    _listen(_sheetSetState != null ? _confirmByVoice : _sendCartCommand);
  }

  void _showReceiptDialog(Map<String, dynamic> orderData) {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: AppConstants.surfaceWhite,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (ctx) {
        final total = (orderData['total_amount'] ?? 0.0).toDouble();
        final orderId = ReceiptHelper.label(orderData);
        final isKhata = (orderData['amount_added_to_khata'] ?? 0.0) > 0;
        final custName = orderData['customer_name'] ?? walkInLabel;

        return SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Container(
                  width: 56,
                  height: 56,
                  decoration: const BoxDecoration(
                    color: AppConstants.softGreenChip,
                    shape: BoxShape.circle,
                  ),
                  child: const Icon(Icons.check_circle_rounded, color: AppConstants.deepEmerald, size: 36),
                ),
                const SizedBox(height: 12),
                Text(
                  'Sale Recorded! / فروخت درج ہو گئی',
                  style: GoogleFonts.instrumentSerif(
                    color: AppConstants.charcoal,
                    fontSize: 22,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  '$orderId • $custName • Rs. ${total.toStringAsFixed(0)}',
                  textAlign: TextAlign.center,
                  style: const TextStyle(
                    color: AppConstants.textMuted,
                    fontSize: 14,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                if (isKhata) ...[
                  const SizedBox(height: 6),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                    decoration: BoxDecoration(
                      color: AppConstants.softRedChip,
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Text(
                      'Khata: $custName (Rs. ${(orderData['amount_added_to_khata'] as num).toStringAsFixed(0)})',
                      style: const TextStyle(color: AppConstants.alertRed, fontSize: 12, fontWeight: FontWeight.bold),
                    ),
                  ),
                ],
                const SizedBox(height: 20),
                // WhatsApp Share Button
                SizedBox(
                  width: double.infinity,
                  height: 48,
                  child: ElevatedButton.icon(
                    onPressed: () {
                      ReceiptHelper.shareReceipt(context, orderData);
                    },
                    icon: const Icon(Icons.share, color: Colors.white, size: 20),
                    label: const Text(
                      'Share Receipt on WhatsApp (واٹس ایپ رسید)',
                      style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold),
                    ),
                    style: ElevatedButton.styleFrom(
                      backgroundColor: const Color(0xFF25D366),
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                      elevation: 0,
                    ),
                  ),
                ),
                const SizedBox(height: 10),
                // Thermal Print Button
                SizedBox(
                  width: double.infinity,
                  height: 48,
                  child: OutlinedButton.icon(
                    onPressed: () {
                      ReceiptHelper.printReceiptPdf(orderData);
                    },
                    icon: const Icon(Icons.print_rounded, color: AppConstants.deepEmerald, size: 20),
                    label: const Text(
                      'Print Thermal Receipt (پرنٹ رسید)',
                      style: TextStyle(color: AppConstants.deepEmerald, fontWeight: FontWeight.bold),
                    ),
                    style: OutlinedButton.styleFrom(
                      side: const BorderSide(color: AppConstants.deepEmerald),
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                    ),
                  ),
                ),
                const SizedBox(height: 10),
                TextButton(
                  onPressed: () => Navigator.pop(ctx),
                  child: Text(_bills.waiting > 0 || !_bills.current.isBlank ? 'Next bill: ${_bills.current.label} (اگلا بل)' : 'New Sale (نئی فروخت)', style: const TextStyle(color: AppConstants.textMuted, fontWeight: FontWeight.bold)),
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  /// Saves the whole cart as one order: online, or queued on the phone with its client_id (SRS FR-13).
  Future<void> _completeSale() async {
    if (_isSubmitting) return; // the button and "haan" together save one sale
    final problem = _problem;
    if (problem != null) {
      _toast(problem);
      return;
    }
    setState(() {
      _isSubmitting = true;
      _handsFree = false;
    });
    final now = DateTime.now();
    final clientId = _bills.current.clientId;
    final payload = buildOrderPayload(
      cart: _cart,
      mode: _payMode,
      wallet: _wallet,
      clientId: clientId,
      now: now,
      customer: _selectedCustomer,
      walkIn: _walkInController.text,
      discount: _discount,
      paidNow: _paidNow,
    );

    try {
      final res = await ApiClient().post('/orders', payload);
      final saved = {...payload, ...Map<String, dynamic>.from(res as Map)};
      saved['customer_name'] ??= walkInLabel;
      if (!mounted) return;
      _resetAfterSale();
      _showReceiptDialog(saved);
      _loadData();
    } on ApiRefused catch (e) {
      // The server refused the sale (e.g. not enough stock, credit limit):
      // nothing was saved, so do not queue it or show a receipt. The cart stays as it is.
      if (!mounted) return;
      setState(() => _isSubmitting = false);
      _toast(e.message);
    } catch (_) {
      // No connection, timeout, dropped connection or a server/proxy error: keep the
      // sale on the phone with the same client_id, so a later sync cannot duplicate it.
      await DatabaseHelper.instance.queueOfflineOrder(clientId, jsonEncode(payload));
      await DatabaseHelper.instance.applyOfflineSale(payload);
      final products = await DatabaseHelper.instance.getCachedProducts();
      final customers = await DatabaseHelper.instance.getCachedCustomers();
      if (!mounted) return;
      _resetAfterSale();
      setState(() {
        if (products.isNotEmpty) _availableProducts = products;
        if (customers.isNotEmpty) _customers = customers;
        _bills.refresh(products: products, customers: customers); // the other bills see the stock that is left
      });
      _showReceiptDialog(payload);
    }
  }

  void _resetAfterSale() {
    setState(() {
      _bills.close(_bills.current); // paid: only this bill goes, and the next one waiting is shown
      _showTexts();
      _isSubmitting = false;
      _voiceReply = null;
      _heard = '';
      _choices = [];
    });
    _keepBills();
  }

  // ── Voice ─────────────────────────────────────────────────────────────────
  Future<void> _say(String text) async {
    final spoken = _english ? text.replaceAll(RegExp(r'[^\x20-\x7E]'), ' ').trim() : spokenPart(text);
    if (spoken.isEmpty) return;
    try {
      await _tts.setLanguage(_english ? 'en-US' : 'ur-PK');
      await _tts.speak(spoken);
    } catch (_) {}
  }

  Future<void> _listen(void Function(String) onHeard) async {
    if (_listening) return;
    if (!_speechReady) {
      if (_speechStarting) return; // the speech model is still downloading
      _speechStarting = true;
      String? status;
      try {
        _speech ??= await createSpeechEngine(vocabulary: [
          for (final p in _availableProducts) ...[p.urduName ?? "", p.name, ...p.aliases]
        ]);
        _speechReady = await _speech!.initialize(
          onStatus: (m) {
            status = m;
            if (mounted) setState(() => _voiceReply = m);
          },
          onDone: () {
            if (_listening) _stopListening();
          },
          onError: () {
            if (mounted) setState(() => _listening = false);
            _sheetSetState?.call(() {});
          },
        );
      } catch (_) {
        _speechReady = false;
      } finally {
        _speechStarting = false;
      }
      if (!mounted) return;
      if (!_speechReady) {
        setState(() => _handsFree = false);
        // A failed model download has said so itself: do not blame the microphone
        _toast(status ?? 'Microphone permission not granted or unavailable.');
        return;
      }
      if (status != null) setState(() => _voiceReply = null);
    }
    final engine = _speech!;
    await _tts.stop();
    _onHeard = onHeard;
    setState(() {
      _listening = true;
      _heard = '';
    });
    _sheetSetState?.call(() {});
    _silenceTimer?.cancel();
    // Whisper decides itself when the speaker has finished; the phone's recogniser needs these timers
    if (!engine.detectsEndOfSpeech) {
      _silenceTimer = Timer(const Duration(seconds: 6), () {
        if (_listening && _heard.trim().isEmpty) _stopListening();
      });
    }
    try {
      await engine.listen(
        lang: _english ? 'en' : 'ur',
        pauseFor: const Duration(milliseconds: 1600),
        onResult: (words, isFinal) {
          if (!mounted) return;
          if (words.isNotEmpty) setState(() => _heard = words);
          _sheetSetState?.call(() {});
          if (isFinal) {
            _stopListening();
            return;
          }
          if (engine.detectsEndOfSpeech) return;
          _silenceTimer?.cancel();
          _silenceTimer = Timer(const Duration(milliseconds: 1800), () {
            if (_listening) _stopListening();
          });
        },
      );
    } catch (_) {
      _stopListening();
    }
  }

  Future<void> _stopListening({bool send = true}) async {
    _silenceTimer?.cancel();
    if (!_listening) return;
    _listening = false;
    try {
      final last = await _speech?.stop();
      if (last != null && last.trim().isNotEmpty) _heard = last;
    } catch (_) {}
    if (mounted) setState(() {});
    _sheetSetState?.call(() {});
    final text = _heard.trim();
    final handler = _onHeard;
    _onHeard = null;
    if (send && text.isEmpty && _handsFree) {
      // Nothing said: hands-free ends here; one tap on the mic starts it again
      setState(() => _handsFree = false);
      _sheetSetState?.call(() {});
    }
    if (send && text.isNotEmpty && handler != null) handler(text);
  }

  /// One spoken command for the cart: the server reads it against the cart and sends the new cart back.
  Future<void> _sendCartCommand(String text, {Map<String, dynamic>? prefer}) async {
    if (_voiceBusy) return;
    setState(() {
      _voiceBusy = true;
      _heard = text;
    });
    try {
      final res = Map<String, dynamic>.from(await ApiClient().post('/ai/cart', {
        'text': text,
        'cart': _cart.toServerCart(),
        'customer_id': _selectedCustomer?.id,
        'walk_in_name': _selectedCustomer == null ? walkInName(_walkInController.text) : null,
        'discount': _discount.clamp(0.0, double.infinity),
        if (prefer != null) 'prefer': prefer,
      }) as Map);
      if (!mounted) return;
      final complete = _cart.replaceFrom(res['cart'] as List? ?? const [], _availableProducts);
      if (!complete) _loadData();
      final cust = res['customer'];
      if (cust is Map && cust['id'] != null) {
        _selectedCustomer = _customers.where((c) => c.id == cust['id']).firstOrNull ?? _selectedCustomer;
      } else if (res['walk_in'] == true || res['walk_in_name'] != null) {
        _selectedCustomer = null;
      }
      if (res['walk_in_name'] is String) _walkInController.text = res['walk_in_name'];
      final disc = (res['discount'] as num?)?.toDouble();
      if (disc != null) _discountController.text = disc > 0 ? formatQty(disc) : '';
      final method = res['payment_method'] as String?;
      if (method != null) {
        if (method == 'credit') {
          _payMode = PayMode.credit;
        } else if (method == 'partial') {
          _payMode = PayMode.partial;
          final paid = (res['paid_now'] as num?)?.toDouble();
          if (paid != null) _paidNowController.text = formatQty(paid);
        } else {
          _payMode = PayMode.full;
          if (posWallets.contains(method)) _wallet = method;
        }
      }
      final options = [
        for (final o in (res['options'] as List? ?? const [])) Map<String, dynamic>.from(o as Map)
      ];
      setState(() {
        _voiceReply = res['reply'] as String? ?? '';
        _voiceOk = res['ok'] == true;
        _voiceBusy = false;
        _choices = res['ok'] == true ? [] : options;
        _choiceWord = res['unknown_word'] as String?;
        _choiceText = text;
        _rememberChoice = res['learn'] == true;
      });
      _refresh();
      if (res['action'] == 'new_customer') {
        // "naya customer Tariq": the form opens filled in; the customer is saved only when Add is tapped
        setState(() => _handsFree = false);
        _say(_voiceReply ?? '');
        final nc = res['new_customer'] is Map ? Map<String, dynamic>.from(res['new_customer'] as Map) : const {};
        await _addCustomer(name: nc['name'] as String?, phone: nc['phone'] as String?);
        _refresh();
        return;
      }
      if ((res['action'] == 'checkout' && res['ok'] == true) || res['needs_customer'] == true) {
        _confirmTries = 0;
        _openCheckout(); // the whole cart, read back; "haan" saves it
      }
      await _say(_voiceReply ?? '');
      _listenAgain();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _voiceBusy = false;
        _voiceOk = false;
        _handsFree = false;
        _voiceReply = e is ApiRefused
            ? e.message
            : 'Voice needs a connection to the server. Use the + buttons meanwhile. / آواز کے لیے انٹرنیٹ چاہیے۔';
      });
      _refresh();
    }
  }

  /// The shopkeeper picked what a spoken word meant: the same command is read again with that product, and the
  /// word is saved as one of its names when the owner ticked "remember".
  Future<void> _pickChoice(Map<String, dynamic> option) async {
    if (_listening) await _stopListening(send: false);
    final word = _choiceWord;
    final text = _choiceText;
    final remember = _isOwner && _rememberChoice && word != null;
    final bill = _bills.current;
    setState(() => _choices = []);
    if (remember) {
      try {
        await ApiClient().post('/products/${option['product_id']}/aliases', {'alias': word});
        _toast('✅ "$word" = ${option['name']} (saved / یاد کر لیا)', error: false);
        _loadData();
      } catch (_) {
        // not saved (no connection): the command still goes through below
      }
    }
    if (_bills.current != bill) return; // the cashier has moved to another bill meanwhile
    if (text != null && word != null) {
      await _sendCartCommand(text, prefer: {'word': word, 'product_id': option['product_id']});
      return;
    }
    final p = _availableProducts.where((x) => x.id == option['product_id']).firstOrNull;
    if (p == null) return;
    final q = await _askQuantity(p, title: 'Add ${p.name}');
    if (q != null && q > 0) _addToCart(p, q);
  }

  Widget _choiceButtons() {
    if (_choices.isEmpty || _listening || _voiceBusy) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: 6),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Wrap(spacing: 6, runSpacing: 4, children: [
            for (final o in _choices)
              ActionChip(
                key: Key('choice_${o['product_id']}'),
                label: Text('${o['name']}'),
                onPressed: () => _pickChoice(o),
              ),
          ]),
          if (_isOwner && _choiceWord != null)
            InkWell(
              key: const Key('remember_choice'),
              onTap: () => setState(() => _rememberChoice = !_rememberChoice),
              child: Row(mainAxisSize: MainAxisSize.min, children: [
                Checkbox(
                  value: _rememberChoice,
                  visualDensity: VisualDensity.compact,
                  onChanged: (v) => setState(() => _rememberChoice = v ?? false),
                ),
                Flexible(
                  child: Text('Remember "$_choiceWord" for the one I pick / یاد رکھیں',
                      style: const TextStyle(fontSize: 11, color: AppConstants.charcoal)),
                ),
              ]),
            ),
        ],
      ),
    );
  }

  Widget _voiceBar() {
    if (!_listening && !_voiceBusy && _voiceReply == null && _heard.isEmpty) return const SizedBox.shrink();
    return Container(
      key: const Key('voice_bar'),
      margin: const EdgeInsets.fromLTRB(16, 0, 16, 8),
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: _voiceOk ? AppConstants.softGreenChip : AppConstants.softRedChip,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Row(
        children: [
          Icon(_listening ? Icons.hearing : (_voiceOk ? Icons.check_circle_outline : Icons.info_outline),
              color: _voiceOk ? AppConstants.deepEmerald : AppConstants.alertRed, size: 20),
          const SizedBox(width: 8),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (_heard.isNotEmpty)
                  Text('"$_heard"', style: const TextStyle(fontStyle: FontStyle.italic, fontSize: 13, color: AppConstants.charcoal)),
                if (_listening && _heard.isEmpty) const Text('Listening… / بولیں…', style: TextStyle(fontSize: 13)),
                if (_handsFree && !_listening && !_voiceBusy)
                  const Text('Next item, or "bas" to finish / اگلی چیز بولیں یا "بس"',
                      key: Key('hands_free_hint'), style: TextStyle(fontSize: 11, color: AppConstants.textMuted)),
                if (_voiceBusy) const LinearProgressIndicator(minHeight: 2),
                if (_voiceReply != null && !_listening)
                  Text(_voiceReply!, style: const TextStyle(fontSize: 12, color: AppConstants.charcoal)),
                _choiceButtons(),
              ],
            ),
          ),
          IconButton(
            icon: const Icon(Icons.close, size: 18),
            onPressed: () => setState(() {
              _voiceReply = null;
              _heard = '';
              _choices = [];
            }),
          ),
        ],
      ),
    );
  }

  Widget _searchField() => TextField(
              controller: _searchController,
              onChanged: (_) => setState(() {}),
              decoration: InputDecoration(
                hintText: 'Search item / آئٹم تلاش کریں',
                hintStyle: const TextStyle(fontSize: 14, color: AppConstants.textMuted),
                prefixIcon: const Icon(Icons.search, color: AppConstants.deepEmerald),
                suffixIcon: _searchController.text.isNotEmpty
                    ? IconButton(
                        icon: const Icon(Icons.clear, size: 18),
                        onPressed: () {
                          _searchController.clear();
                          setState(() {});
                        },
                      )
                    : null,
                contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
                filled: true,
                fillColor: AppConstants.surfaceWhite,
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(12),
                  borderSide: const BorderSide(color: AppConstants.softBorder),
                ),
                enabledBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(12),
                  borderSide: const BorderSide(color: AppConstants.softBorder),
                ),
              ),
            );

  Widget _productList() => Expanded(
            child: _filteredProducts.isEmpty
                ? Center(
                    child: Text(
                      _searchController.text.isNotEmpty ? 'No matching product found' : 'No products available',
                      style: const TextStyle(color: AppConstants.textMuted, fontSize: 16),
                    ),
                  )
                : ListView.builder(
                    padding: const EdgeInsets.fromLTRB(16, 4, 16, 80),
                    itemCount: _filteredProducts.length,
                    itemBuilder: (ctx, idx) {
                      final prod = _filteredProducts[idx];
                      final qtyInCart = _cart.qtyOf(prod.id);
                      return Container(
                        margin: const EdgeInsets.only(bottom: 10),
                        decoration: BoxDecoration(
                          color: AppConstants.surfaceWhite,
                          borderRadius: BorderRadius.circular(16),
                          border: Border.all(color: qtyInCart > 0 ? AppConstants.warmSage : AppConstants.softBorder),
                        ),
                        child: ListTile(
                          contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
                          onTap: isOutOfStock(prod)
                              ? null
                              : () async {
                                  final q = await _askQuantity(prod, title: 'Add ${prod.name}');
                                  if (q != null && q > 0) _addToCart(prod, q);
                                },
                          title: Text(prod.name, style: const TextStyle(color: AppConstants.charcoal, fontWeight: FontWeight.bold, fontSize: 16)),
                          subtitle: Padding(
                            padding: const EdgeInsets.only(top: 4),
                            child: Text(
                              isOutOfStock(prod)
                                  ? 'Rs. ${formatQty(prod.sellingPrice)} | Out of stock'
                                  : 'Rs. ${formatQty(prod.sellingPrice)} | Stock: ${formatQty(prod.currentStock)} ${prod.unit}',
                              style: TextStyle(
                                  color: isOutOfStock(prod) ? AppConstants.alertRed : AppConstants.textMuted, fontSize: 13),
                            ),
                          ),
                          trailing: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              if (qtyInCart > 0)
                                Container(
                                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                                  decoration: BoxDecoration(color: AppConstants.softGreenChip, borderRadius: BorderRadius.circular(8)),
                                  child: Text('${formatQty(qtyInCart)} ${prod.unit}',
                                      style: const TextStyle(color: AppConstants.deepEmerald, fontWeight: FontWeight.bold, fontSize: 13)),
                                ),
                              IconButton(
                                icon: Icon(Icons.add_circle,
                                    color: canAddOne(qtyInCart, prod.currentStock) ? AppConstants.deepEmerald : AppConstants.textMuted,
                                    size: 28),
                                tooltip: canAddOne(qtyInCart, prod.currentStock) ? 'Add one' : 'No more in stock',
                                // Never more in the cart than the stock on hand (it would only fail at checkout).
                                onPressed: () => _addToCart(prod, 1),
                              ),
                            ],
                          ),
                        ),
                      );
                    },
                  ),
          );

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppConstants.creamBg,
      appBar: AppBar(
        title: Text('New Sale & POS', style: GoogleFonts.instrumentSerif(color: AppConstants.charcoal, fontSize: 24, fontWeight: FontWeight.bold)),
        backgroundColor: AppConstants.creamBg,
        elevation: 0,
        iconTheme: const IconThemeData(color: AppConstants.charcoal),
        actions: [
          TextButton(
            onPressed: () => setState(() => _english = !_english),
            child: Text(_english ? 'EN' : 'اردو', style: const TextStyle(color: AppConstants.deepEmerald, fontWeight: FontWeight.bold)),
          ),
        ],
      ),
      body: Column(
        children: [
          // Instant search by name
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 8),
            child: Row(children: [
              Expanded(child: _searchField()),
              const SizedBox(width: 8),
              // Voice for the cart: "2 kilo chawal", "cheeni 2 kilo kar do", "chawal hata do", "bas"
              IconButton.filled(
                key: const Key('pos_mic'),
                tooltip: 'Say an item: "2 kilo chawal", "cheeni hata do", "bas"',
                style: IconButton.styleFrom(
                  backgroundColor: _listening || _handsFree ? AppConstants.alertRed : AppConstants.deepEmerald,
                  minimumSize: const Size(48, 48),
                ),
                onPressed: _voiceBusy
                    ? null
                    : () {
                        if (_listening || _handsFree) {
                          setState(() => _handsFree = false); // stop: the mic does not open again
                          _stopListening();
                        } else {
                          setState(() => _handsFree = true);
                          _listen(_sendCartCommand);
                        }
                      },
                icon: Icon(_listening || _handsFree ? Icons.stop : Icons.mic, color: Colors.white),
              ),
            ]),
          ),
          PosBillTabs(
            bills: _bills,
            locked: _billsLocked,
            onSelect: (b) => _changeBill(() => _bills.switchTo(b)),
            onNew: _newBill,
          ),
          _voiceBar(),
          _productList(),
          PosCartPanel(
            cart: _cart,
            onChanged: _refresh,
            onEditQuantity: _editLine,
            onIncrement: (line) => _addToCart(line.product, 1),
            onCheckout: _openCheckout,
            onClear: _clearCart,
            customerLabel: _customerLabel,
            discount: _discount.clamp(0.0, double.infinity),
            onCustomerTap: _pickCustomer,
            maxListHeight: MediaQuery.of(context).size.height * 0.22,
          ),
        ],
      ),
    );
  }
}
