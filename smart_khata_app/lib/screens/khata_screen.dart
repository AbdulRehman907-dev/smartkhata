import 'dart:convert';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import '../core/api_client.dart';
import '../core/constants.dart';
import '../core/khata_balance.dart';
import '../models/customer.dart';
import '../core/database_helper.dart';
import '../core/statement_helper.dart';

class KhataScreen extends StatefulWidget {
  const KhataScreen({super.key});

  @override
  State<KhataScreen> createState() => _KhataScreenState();
}

class _KhataScreenState extends State<KhataScreen> {
  List<Customer> _customers = [];
  bool _isLoading = true;
  int _activeFilter = 0; // 0: All, 1: With Due Balance, 2: Settled
  final _searchController = TextEditingController();

  final List<String> _customerTypes = [
    'Regular (عام گاہک)',
    'Merchant (دکاندار)',
    'Farmer (زمیندار)',
    'Wholesaler (ہول سیلر)',
  ];

  @override
  void initState() {
    super.initState();
    _fetchCustomers();
  }

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _fetchCustomers() async {
    setState(() => _isLoading = true);
    try {
      final client = ApiClient();
      final data = await client.get('/customers');
      if (data is List) {
        final custs = data.map((c) => Customer.fromJson(c)).toList();
        setState(() {
          _customers = custs;
          _isLoading = false;
        });
        await DatabaseHelper.instance.saveCustomers(custs);
      } else {
        setState(() => _isLoading = false);
      }
    } catch (e) {
      // Offline fallback: load cached customers from SQLite
      try {
        final cached = await DatabaseHelper.instance.getCachedCustomers();
        if (cached.isNotEmpty && mounted) {
          setState(() {
            _customers = cached;
            _isLoading = false;
          });
          return;
        }
      } catch (_) {}
      setState(() => _isLoading = false);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('Failed to load customers: $e'),
            backgroundColor: AppConstants.alertRed,
            action: SnackBarAction(
              label: 'RETRY',
              textColor: Colors.white,
              onPressed: _fetchCustomers,
            ),
          ),
        );
      }
    }
  }

  // ── Create & Update Customer Dialog ────────────────────────────────────────
  void _showAddEditCustomerDialog({Customer? customer}) {
    final isEditing = customer != null;
    final nameController = TextEditingController(text: customer?.name ?? '');
    final phoneController = TextEditingController(text: customer?.phone ?? '');
    final addressController = TextEditingController(text: customer?.address ?? '');
    final openingBalanceController = TextEditingController(text: '0');
    final creditLimitController = TextEditingController(
        text: (customer != null && customer.creditLimit > 0) ? customer.creditLimit.toStringAsFixed(0) : '');

    String selectedType = customer?.type ?? 'regular';
    String matchedTypeOption = _customerTypes.firstWhere(
      (t) => t.toLowerCase().startsWith(selectedType.toLowerCase()),
      orElse: () => 'Regular (عام گاہک)',
    );

    bool isSubmitting = false;

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: AppConstants.surfaceWhite,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (ctx) => StatefulBuilder(
        builder: (context, setModalState) {
          return Padding(
            padding: EdgeInsets.only(
              bottom: MediaQuery.of(context).viewInsets.bottom,
              top: 20,
              left: 20,
              right: 20,
            ),
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(
                        isEditing ? 'Edit Customer / کسٹمر تبدیل کریں' : 'Add Customer / نیا کھاتہ کھولیں',
                        style: GoogleFonts.instrumentSerif(
                          color: AppConstants.charcoal,
                          fontSize: 22,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      IconButton(
                        icon: const Icon(Icons.close, color: AppConstants.textMuted),
                        onPressed: () => Navigator.pop(ctx),
                      ),
                    ],
                  ),
                  const Divider(),
                  const SizedBox(height: 10),

                  // 1. Customer Name
                  Text('Customer Full Name (کسٹمر کا نام) *', style: GoogleFonts.inter(fontWeight: FontWeight.w600, fontSize: 13)),
                  const SizedBox(height: 4),
                  TextField(
                    controller: nameController,
                    decoration: const InputDecoration(
                      hintText: 'e.g. Muhammad Ali / حاجی اسلم',
                      prefixIcon: Icon(Icons.person_outline, color: AppConstants.textMuted),
                    ),
                  ),
                  const SizedBox(height: 12),

                  // 2. Phone Number
                  Text('Phone / WhatsApp Number (موبائل نمبر) *', style: GoogleFonts.inter(fontWeight: FontWeight.w600, fontSize: 13)),
                  const SizedBox(height: 4),
                  TextField(
                    controller: phoneController,
                    keyboardType: TextInputType.phone,
                    decoration: const InputDecoration(
                      hintText: '03001234567',
                      prefixIcon: Icon(Icons.phone_outlined, color: AppConstants.textMuted),
                    ),
                  ),
                  const SizedBox(height: 12),

                  // 3. Customer Type Dropdown
                  Text('Customer Category (کسٹمر کی قسم)', style: GoogleFonts.inter(fontWeight: FontWeight.w600, fontSize: 13)),
                  const SizedBox(height: 4),
                  DropdownButtonFormField<String>(
                    initialValue: matchedTypeOption,
                    decoration: const InputDecoration(contentPadding: EdgeInsets.symmetric(horizontal: 12, vertical: 10)),
                    items: _customerTypes
                        .map((t) => DropdownMenuItem(value: t, child: Text(t, style: GoogleFonts.inter(fontSize: 13))))
                        .toList(),
                    onChanged: (val) {
                      if (val != null) setModalState(() => matchedTypeOption = val);
                    },
                  ),
                  const SizedBox(height: 12),

                  // 4. Address
                  Text('Address / Mohalla (پتہ یا محلہ)', style: GoogleFonts.inter(fontWeight: FontWeight.w600, fontSize: 13)),
                  const SizedBox(height: 4),
                  TextField(
                    controller: addressController,
                    decoration: const InputDecoration(
                      hintText: 'e.g. Street 4, Main Bazar Sahiwal',
                      prefixIcon: Icon(Icons.location_on_outlined, color: AppConstants.textMuted),
                    ),
                  ),
                  const SizedBox(height: 12),

                  // Credit limit (SRS UC-03): employees cannot sell beyond it; the owner can
                  Text('Credit Limit (ادھار کی حد)', style: GoogleFonts.inter(fontWeight: FontWeight.w600, fontSize: 13)),
                  const SizedBox(height: 4),
                  TextField(
                    controller: creditLimitController,
                    keyboardType: const TextInputType.numberWithOptions(decimal: true),
                    decoration: const InputDecoration(
                      hintText: 'e.g. 5000 (leave empty for no limit)',
                      prefixIcon: Icon(Icons.speed_outlined, color: AppConstants.textMuted),
                    ),
                  ),
                  const SizedBox(height: 12),

                  // 5. Opening Balance (Only for new customers)
                  if (!isEditing) ...[
                    Text('Opening Udhaar Balance (پہلے سے ادھار)', style: GoogleFonts.inter(fontWeight: FontWeight.w600, fontSize: 13)),
                    const SizedBox(height: 4),
                    TextField(
                      controller: openingBalanceController,
                      keyboardType: const TextInputType.numberWithOptions(decimal: true),
                      decoration: const InputDecoration(
                        hintText: 'e.g. 1500 (Optional)',
                        prefixIcon: Icon(Icons.account_balance_wallet_outlined, color: AppConstants.textMuted),
                      ),
                    ),
                    const SizedBox(height: 12),
                  ],

                  const SizedBox(height: 16),

                  // Save Button
                  SizedBox(
                    width: double.infinity,
                    height: 48,
                    child: ElevatedButton(
                      style: ElevatedButton.styleFrom(
                        backgroundColor: AppConstants.deepEmerald,
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                      ),
                      onPressed: isSubmitting
                          ? null
                          : () async {
                              final name = nameController.text.trim();
                              final phone = phoneController.text.trim();
                              final address = addressController.text.trim();
                              final openingBal = double.tryParse(openingBalanceController.text.trim()) ?? 0.0;

                              if (name.isEmpty) {
                                ScaffoldMessenger.of(context).showSnackBar(
                                  const SnackBar(
                                    content: Text('Please enter customer name'),
                                    backgroundColor: AppConstants.alertRed,
                                  ),
                                );
                                return;
                              }

                              setModalState(() => isSubmitting = true);
                              try {
                                final client = ApiClient();
                                final typeClean = matchedTypeOption.split(' (')[0].toLowerCase();
                                // Send the limit only when one was typed: a customer loaded from the
                                // offline cache has no limit stored, and 0 would erase the real one.
                                final limitText = creditLimitController.text.trim().replaceAll(',', '');
                                final creditLimit = double.tryParse(limitText);
                                final payload = {
                                  'name': name,
                                  'phone': phone,
                                  'address': address,
                                  'type': typeClean,
                                  if (creditLimit != null) 'credit_limit': creditLimit,
                                  if (!isEditing) 'opening_balance': openingBal,
                                };

                                if (isEditing) {
                                  await client.put('/customers/${customer.id}', payload);
                                } else {
                                  await client.post('/customers', payload);
                                }

                                if (ctx.mounted) Navigator.pop(ctx);
                                _fetchCustomers();

                                if (mounted) {
                                  ScaffoldMessenger.of(this.context).showSnackBar(
                                    SnackBar(
                                      content: Text(isEditing ? '✅ Customer updated successfully' : '✅ New Khata opened for $name'),
                                      backgroundColor: AppConstants.deepEmerald,
                                    ),
                                  );
                                }
                              } catch (err) {
                                setModalState(() => isSubmitting = false);
                                if (ctx.mounted) {
                                  ScaffoldMessenger.of(ctx).showSnackBar(
                                    SnackBar(content: Text('Error: $err'), backgroundColor: AppConstants.alertRed),
                                  );
                                }
                              }
                            },
                      child: isSubmitting
                          ? const SizedBox(height: 20, width: 20, child: CircularProgressIndicator(color: Colors.white, strokeWidth: 2))
                          : Text(
                              isEditing ? 'UPDATE CUSTOMER (محفوظ کریں)' : 'OPEN KHATA (کھاتہ درج کریں)',
                              style: GoogleFonts.inter(color: Colors.white, fontWeight: FontWeight.bold, fontSize: 14),
                            ),
                    ),
                  ),
                  const SizedBox(height: 24),
                ],
              ),
            ),
          );
        },
      ),
    );
  }

  // ── Customer Action Menu Bottom Sheet ──────────────────────────────────────
  void _showCustomerActionsModal(Customer customer) {
    showModalBottomSheet(
      context: context,
      backgroundColor: AppConstants.surfaceWhite,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (ctx) => Padding(
        padding: const EdgeInsets.all(20.0),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Container(
                  width: 50,
                  height: 50,
                  decoration: const BoxDecoration(
                    color: AppConstants.softGreenChip,
                    shape: BoxShape.circle,
                  ),
                  child: Center(
                    child: Text(
                      _getInitials(customer.name),
                      style: GoogleFonts.inter(
                        color: AppConstants.deepEmerald,
                        fontWeight: FontWeight.bold,
                        fontSize: 16,
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        customer.name,
                        style: GoogleFonts.inter(fontWeight: FontWeight.bold, fontSize: 17, color: AppConstants.charcoal),
                      ),
                      Text(
                        customer.phone.isNotEmpty ? '+92 ${customer.phone}' : 'No phone recorded',
                        style: GoogleFonts.inter(color: AppConstants.textMuted, fontSize: 13),
                      ),
                    ],
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                  decoration: BoxDecoration(
                    color: _balanceChip(customer),
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: Text(
                    _balanceText(customer),
                    style: GoogleFonts.inter(
                      color: _balanceColor(customer),
                      fontWeight: FontWeight.bold,
                      fontSize: 13,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 20),

            // Action 1: Record Payment
            ListTile(
              leading: Container(
                padding: const EdgeInsets.all(8),
                decoration: BoxDecoration(color: AppConstants.softGreenChip, borderRadius: BorderRadius.circular(8)),
                child: const Icon(Icons.payment_rounded, color: AppConstants.deepEmerald, size: 22),
              ),
              title: Text('Record Payment / وصولی درج کریں', style: GoogleFonts.inter(fontWeight: FontWeight.w600, fontSize: 14)),
              subtitle: Text('Receive cash or online transfer from customer', style: GoogleFonts.inter(fontSize: 12, color: AppConstants.textMuted)),
              onTap: () {
                Navigator.pop(ctx);
                _showRecordPaymentDialog(customer);
              },
            ),

            // Action 2: Monthly statement PDF (replaces the WhatsApp text bill)
            ListTile(
              leading: Container(
                padding: const EdgeInsets.all(8),
                decoration: BoxDecoration(color: const Color(0xFFE8F5E9), borderRadius: BorderRadius.circular(8)),
                child: const Icon(Icons.picture_as_pdf_outlined, color: Color(0xFF2E7D32), size: 22),
              ),
              title: Text('Monthly Statement (PDF) / ماہانہ اسٹیٹمنٹ', style: GoogleFonts.inter(fontWeight: FontWeight.w600, fontSize: 14)),
              subtitle: Text('Products bought, credit and payments for a month — share on WhatsApp', style: GoogleFonts.inter(fontSize: 12, color: AppConstants.textMuted)),
              onTap: () {
                Navigator.pop(ctx);
                StatementHelper.shareMonthlyStatement(context, customerId: customer.id, customerName: customer.name);
              },
            ),

            // Action 3: Transaction History
            ListTile(
              leading: Container(
                padding: const EdgeInsets.all(8),
                decoration: BoxDecoration(color: AppConstants.creamBg, borderRadius: BorderRadius.circular(8)),
                child: const Icon(Icons.history_edu_outlined, color: AppConstants.charcoal, size: 22),
              ),
              title: Text('Transaction History / کھاتہ ہسٹری', style: GoogleFonts.inter(fontWeight: FontWeight.w600, fontSize: 14)),
              subtitle: Text('All credit sales and payments on screen', style: GoogleFonts.inter(fontSize: 12, color: AppConstants.textMuted)),
              onTap: () {
                Navigator.pop(ctx);
                _showTransactionHistoryModal(customer);
              },
            ),

            // Action 4: Edit Customer
            ListTile(
              leading: Container(
                padding: const EdgeInsets.all(8),
                decoration: BoxDecoration(color: const Color(0xFFEFF6FF), borderRadius: BorderRadius.circular(8)),
                child: const Icon(Icons.edit_outlined, color: Colors.blueAccent, size: 22),
              ),
              title: Text('Edit Customer / معلومات تبدیل کریں', style: GoogleFonts.inter(fontWeight: FontWeight.w600, fontSize: 14)),
              subtitle: Text('Update phone number, address or customer type', style: GoogleFonts.inter(fontSize: 12, color: AppConstants.textMuted)),
              onTap: () {
                Navigator.pop(ctx);
                _showAddEditCustomerDialog(customer: customer);
              },
            ),

            // Action 5: Delete Customer
            ListTile(
              leading: Container(
                padding: const EdgeInsets.all(8),
                decoration: BoxDecoration(color: AppConstants.softRedChip, borderRadius: BorderRadius.circular(8)),
                child: const Icon(Icons.delete_outline, color: AppConstants.alertRed, size: 22),
              ),
              title: Text('Delete Account / کھاتہ ڈیلیٹ کریں', style: GoogleFonts.inter(fontWeight: FontWeight.w600, fontSize: 14, color: AppConstants.alertRed)),
              subtitle: Text('Permanently remove customer from store records', style: GoogleFonts.inter(fontSize: 12, color: AppConstants.textMuted)),
              onTap: () {
                Navigator.pop(ctx);
                _confirmDeleteCustomer(customer);
              },
            ),
            const SizedBox(height: 10),
          ],
        ),
      ),
    );
  }

  // ── Record Payment Dialog ──────────────────────────────────────────────────
  void _showRecordPaymentDialog(Customer customer) {
    final amountController = TextEditingController();
    final noteController = TextEditingController(text: 'Khata payment received');
    String paymentMethod = 'cash'; // cash, jazzcash, easypaisa, bank

    showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (context, setDialogState) {
          return AlertDialog(
            backgroundColor: AppConstants.surfaceWhite,
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
            title: Text(
              'Record Payment: ${customer.name}',
              style: GoogleFonts.instrumentSerif(color: AppConstants.charcoal, fontSize: 22, fontWeight: FontWeight.bold),
            ),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Current balance: ${_balanceText(customer)}',
                  style: GoogleFonts.inter(color: _balanceColor(customer), fontWeight: FontWeight.bold, fontSize: 14),
                ),
                const SizedBox(height: 16),
                TextField(
                  controller: amountController,
                  onChanged: (_) => setDialogState(() {}),
                  keyboardType: const TextInputType.numberWithOptions(decimal: true),
                  style: GoogleFonts.inter(color: AppConstants.charcoal, fontSize: 16, fontWeight: FontWeight.bold),
                  decoration: const InputDecoration(
                    labelText: 'Payment Received (PKR)',
                    hintText: 'e.g. 500',
                  ),
                ),
                Builder(builder: (_) {
                  final hint = paymentHint(customer.balanceDue, double.tryParse(amountController.text.trim()));
                  if (hint == null) return const SizedBox.shrink();
                  final advance = hint.contains('advance');
                  return Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: Text(
                      advance ? '⚠️ $hint' : hint,
                      style: GoogleFonts.inter(
                        color: advance ? AppConstants.mutedTerracotta : AppConstants.textMuted,
                        fontSize: 12,
                        fontWeight: advance ? FontWeight.w600 : FontWeight.normal,
                      ),
                    ),
                  );
                }),
                const SizedBox(height: 12),
                Text('Payment Channel', style: GoogleFonts.inter(fontWeight: FontWeight.w600, fontSize: 12, color: AppConstants.textMuted)),
                const SizedBox(height: 4),
                Wrap(
                  spacing: 6,
                  children: [
                    ChoiceChip(
                      label: const Text('💵 Cash'),
                      selected: paymentMethod == 'cash',
                      onSelected: (val) => setDialogState(() => paymentMethod = 'cash'),
                    ),
                    ChoiceChip(
                      label: const Text('🔴 JazzCash'),
                      selected: paymentMethod == 'jazzcash',
                      onSelected: (val) => setDialogState(() => paymentMethod = 'jazzcash'),
                    ),
                    ChoiceChip(
                      label: const Text('🟢 EasyPaisa'),
                      selected: paymentMethod == 'easypaisa',
                      onSelected: (val) => setDialogState(() => paymentMethod = 'easypaisa'),
                    ),
                    ChoiceChip(
                      label: const Text('🏦 Bank'),
                      selected: paymentMethod == 'bank',
                      onSelected: (val) => setDialogState(() => paymentMethod = 'bank'),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: noteController,
                  style: GoogleFonts.inter(color: AppConstants.charcoal),
                  decoration: const InputDecoration(
                    labelText: 'Note / تفصیل',
                    hintText: 'e.g. Partial recovery',
                  ),
                ),
              ],
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(ctx),
                child: Text('CANCEL', style: GoogleFonts.inter(color: AppConstants.textMuted, fontWeight: FontWeight.w600)),
              ),
              ElevatedButton(
                onPressed: () async {
                  final amt = double.tryParse(amountController.text.trim());
                  if (amt == null || amt <= 0) return;
                  // Each payment carries a client id so a retry or a later
                  // sync can never record it twice (SRS FR-04, FR-13).
                  final payment = {
                    'customer_id': customer.id,
                    'amount': amt,
                    'payment_method': paymentMethod,
                    'note': noteController.text.trim(),
                    'client_id': 'pay_${DateTime.now().microsecondsSinceEpoch}',
                  };
                  try {
                    String message;
                    try {
                      await ApiClient().post('/customers/payments', payment);
                      message = '✅ PKR ${amt.toStringAsFixed(0)} recorded for ${customer.name}';
                    } on SocketException {
                      await DatabaseHelper.instance.queueRecord(
                          'pending_khata', payment['client_id'] as String, jsonEncode(payment));
                      message = '✅ PKR ${amt.toStringAsFixed(0)} saved offline for ${customer.name} — will sync when online';
                    }
                    if (ctx.mounted) Navigator.pop(ctx);
                    _fetchCustomers();
                    if (mounted) {
                      ScaffoldMessenger.of(this.context).showSnackBar(
                        SnackBar(content: Text(message), backgroundColor: AppConstants.deepEmerald),
                      );
                    }
                  } catch (e) {
                    if (ctx.mounted) {
                      ScaffoldMessenger.of(ctx).showSnackBar(
                        SnackBar(content: Text(e.toString()), backgroundColor: AppConstants.alertRed),
                      );
                    }
                  }
                },
                style: ElevatedButton.styleFrom(
                  backgroundColor: AppConstants.deepEmerald,
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                ),
                child: Text('SAVE PAYMENT', style: GoogleFonts.inter(color: Colors.white, fontWeight: FontWeight.w600)),
              ),
            ],
          );
        },
      ),
    );
  }

  // ── Delete Customer Confirmation ──────────────────────────────────────────
  void _confirmDeleteCustomer(Customer customer) {
    showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: AppConstants.surfaceWhite,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
        title: Text(
          'Delete Khata Account?',
          style: GoogleFonts.instrumentSerif(color: AppConstants.alertRed, fontSize: 22, fontWeight: FontWeight.bold),
        ),
        content: Text(
          'Are you sure you want to delete ${customer.name}? ${_deleteNote(customer)}',
          style: GoogleFonts.inter(color: AppConstants.charcoal, fontSize: 14),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: Text('CANCEL', style: GoogleFonts.inter(color: AppConstants.textMuted, fontWeight: FontWeight.bold)),
          ),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: AppConstants.alertRed),
            onPressed: () async {
              try {
                final client = ApiClient();
                await client.delete('/customers/${customer.id}');
                if (ctx.mounted) Navigator.pop(ctx);
                _fetchCustomers();
                if (mounted) {
                  ScaffoldMessenger.of(context).showSnackBar(
                    SnackBar(content: Text('🗑️ Khata for ${customer.name} deleted'), backgroundColor: AppConstants.charcoal),
                  );
                }
              } catch (e) {
                if (ctx.mounted) {
                  ScaffoldMessenger.of(ctx).showSnackBar(
                    SnackBar(content: Text('Delete failed: $e'), backgroundColor: AppConstants.alertRed),
                  );
                }
              }
            },
            child: Text('DELETE', style: GoogleFonts.inter(color: Colors.white, fontWeight: FontWeight.bold)),
          ),
        ],
      ),
    );
  }

  // ── Transaction History Modal ──────────────────────────────────────────────
  void _showTransactionHistoryModal(Customer customer) async {
    List<dynamic> history = [];
    try {
      final client = ApiClient();
      final data = await client.get('/customers/${customer.id}/history');
      if (data is List) history = data;
    } catch (_) {}

    if (!mounted) return;
    showModalBottomSheet(
      context: context,
      backgroundColor: AppConstants.surfaceWhite,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(20))),
      builder: (ctx) => Padding(
        padding: const EdgeInsets.all(20.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text(
                  '${customer.name} — Khata History',
                  style: GoogleFonts.instrumentSerif(color: AppConstants.charcoal, fontSize: 22, fontWeight: FontWeight.bold),
                ),
                IconButton(icon: const Icon(Icons.close), onPressed: () => Navigator.pop(ctx)),
              ],
            ),
            Text(
              'Balance: ${_balanceText(customer)}',
              style: GoogleFonts.inter(color: _balanceColor(customer), fontWeight: FontWeight.bold, fontSize: 14),
            ),
            const SizedBox(height: 12),
            const Divider(),
            Expanded(
              child: history.isEmpty
                  ? Center(child: Text('No transaction history found', style: GoogleFonts.inter(color: AppConstants.textMuted)))
                  : ListView.builder(
                      itemCount: history.length,
                      itemBuilder: (c, i) {
                        final item = history[i];
                        final isCreditSale = item['type'] == 'sale_credit';
                        return ListTile(
                          leading: Icon(
                            isCreditSale ? Icons.arrow_upward : Icons.arrow_downward,
                            color: isCreditSale ? AppConstants.alertRed : AppConstants.deepEmerald,
                          ),
                          title: Text(item['description'] ?? '', style: GoogleFonts.inter(color: AppConstants.charcoal, fontWeight: FontWeight.w600)),
                          subtitle: Text(item['date'].toString().split('T')[0], style: GoogleFonts.inter(color: AppConstants.textMuted, fontSize: 12)),
                          trailing: Text(
                            '${isCreditSale ? "+" : "-"} PKR ${item['amount']}',
                            style: GoogleFonts.inter(
                              color: isCreditSale ? AppConstants.alertRed : AppConstants.deepEmerald,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                        );
                      },
                    ),
            ),
          ],
        ),
      ),
    );
  }

  String _getInitials(String name) {
    List<String> parts = name.trim().split(' ');
    if (parts.length >= 2) {
      return '${parts[0][0]}${parts[1][0]}'.toUpperCase();
    } else if (parts.isNotEmpty && parts[0].isNotEmpty) {
      return parts[0][0].toUpperCase();
    }
    return 'C';
  }

  bool _owes(Customer c) => KhataBalance.of(c.balanceDue).kind == BalanceKind.due;

  /// 'Due: PKR 16250', 'Advance: PKR 750' or 'Cleared' (never 'Cleared' for an advance).
  String _balanceText(Customer c) {
    final b = KhataBalance.of(c.balanceDue);
    return b.kind == BalanceKind.cleared ? 'Cleared' : '${b.label}: ${b.pkr}';
  }

  Color _balanceColor(Customer c) => _owes(c) ? AppConstants.alertRed : AppConstants.deepEmerald;

  Color _balanceChip(Customer c) => _owes(c) ? AppConstants.softRedChip : AppConstants.softGreenChip;

  String _deleteNote(Customer c) {
    final b = KhataBalance.of(c.balanceDue);
    return switch (b.kind) {
      BalanceKind.due => 'They owe ${b.pkr}; this will be removed.',
      BalanceKind.advance => 'The shop holds their advance of ${b.pkr}; this will be removed.',
      BalanceKind.cleared => 'Their khata history will be removed.',
    };
  }

  @override
  Widget build(BuildContext context) {
    final filteredCustomers = _customers.where((c) {
      final matchesSearch = _searchController.text.isEmpty ||
          c.name.toLowerCase().contains(_searchController.text.toLowerCase()) ||
          c.phone.contains(_searchController.text);
      if (!matchesSearch) return false;
      if (_activeFilter == 1) return _owes(c);
      if (_activeFilter == 2) return !_owes(c);
      return true;
    }).toList();

    // Dues and advances kept apart: an advance is money the shop holds, not negative udhaar.
    final totals = KhataTotals.of(_customers.map((c) => c.balanceDue));

    return Scaffold(
      backgroundColor: AppConstants.creamBg,
      appBar: AppBar(
        backgroundColor: AppConstants.creamBg,
        elevation: 0,
        leading: IconButton(
          icon: const Icon(Icons.arrow_back, color: AppConstants.charcoal),
          onPressed: () => Navigator.pop(context),
        ),
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Customers & Khata',
              style: GoogleFonts.instrumentSerif(
                color: AppConstants.charcoal,
                fontSize: 24,
                fontWeight: FontWeight.bold,
              ),
            ),
            Text(
              '${_customers.length} total • PKR ${totals.due.toStringAsFixed(0)} due'
              '${totals.advance > 0 ? ' • PKR ${totals.advance.toStringAsFixed(0)} advance' : ''}',
              style: GoogleFonts.inter(
                color: AppConstants.textMuted,
                fontSize: 12,
              ),
            ),
          ],
        ),
      ),
      body: Column(
        children: [
          // 1. Search Bar
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16.0, vertical: 6.0),
            child: TextField(
              controller: _searchController,
              onChanged: (_) => setState(() {}),
              style: GoogleFonts.inter(color: AppConstants.charcoal, fontSize: 15),
              decoration: InputDecoration(
                hintText: 'Search customers by name or phone',
                hintStyle: GoogleFonts.inter(color: AppConstants.textMuted, fontSize: 14),
                prefixIcon: const Icon(Icons.search, color: AppConstants.textMuted),
                suffixIcon: _searchController.text.isNotEmpty
                    ? IconButton(
                        icon: const Icon(Icons.clear, size: 18),
                        onPressed: () => setState(() => _searchController.clear()),
                      )
                    : null,
              ),
            ),
          ),

          // 2. Filter Tabs
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16.0, vertical: 6.0),
            child: Row(
              children: [
                _buildFilterChip('All (${_customers.length})', 0),
                const SizedBox(width: 8),
                _buildFilterChip('Due Balance (${totals.dueCount})', 1),
                const SizedBox(width: 8),
                _buildFilterChip('Settled (${_customers.length - totals.dueCount})', 2),
              ],
            ),
          ),

          // 3. Customer List
          Expanded(
            child: _isLoading
                ? const Center(child: CircularProgressIndicator(color: AppConstants.deepEmerald))
                : RefreshIndicator(
                    onRefresh: _fetchCustomers,
                    color: AppConstants.deepEmerald,
                    child: filteredCustomers.isEmpty
                        ? ListView(
                            children: [
                              SizedBox(height: MediaQuery.of(context).size.height * 0.2),
                              Center(
                                child: Column(
                                  mainAxisAlignment: MainAxisAlignment.center,
                                  children: [
                                    const Icon(Icons.people_outline, size: 64, color: AppConstants.textMuted),
                                    const SizedBox(height: 12),
                                    Text('No customers found', style: GoogleFonts.inter(color: AppConstants.textMuted, fontSize: 16)),
                                    const SizedBox(height: 12),
                                    ElevatedButton.icon(
                                      style: ElevatedButton.styleFrom(backgroundColor: AppConstants.deepEmerald),
                                      icon: const Icon(Icons.person_add, color: Colors.white),
                                      label: const Text('Add First Customer', style: TextStyle(color: Colors.white)),
                                      onPressed: () => _showAddEditCustomerDialog(),
                                    ),
                                  ],
                                ),
                              ),
                            ],
                          )
                        : ListView.builder(
                        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
                        itemCount: filteredCustomers.length,
                        itemBuilder: (ctx, idx) {
                          final c = filteredCustomers[idx];
                          final hasDue = _owes(c);
                          final balance = KhataBalance.of(c.balanceDue);

                          return Container(
                            margin: const EdgeInsets.only(bottom: 10),
                            decoration: BoxDecoration(
                              color: AppConstants.surfaceWhite,
                              borderRadius: BorderRadius.circular(14),
                              border: Border.all(color: hasDue ? AppConstants.alertRed.withValues(alpha: 0.3) : AppConstants.softBorder),
                            ),
                            // The row's own Material shows the tap ripple above the card's white colour.
                            child: Material(
                              type: MaterialType.transparency,
                              borderRadius: BorderRadius.circular(14),
                              clipBehavior: Clip.antiAlias,
                              child: ListTile(
                              contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
                              leading: Container(
                                width: 44,
                                height: 44,
                                decoration: BoxDecoration(
                                  color: hasDue ? AppConstants.softRedChip : AppConstants.softGreenChip,
                                  shape: BoxShape.circle,
                                ),
                                child: Center(
                                  child: Text(
                                    _getInitials(c.name),
                                    style: GoogleFonts.inter(
                                      color: hasDue ? AppConstants.alertRed : AppConstants.deepEmerald,
                                      fontWeight: FontWeight.bold,
                                      fontSize: 14,
                                    ),
                                  ),
                                ),
                              ),
                              title: Text(
                                c.name,
                                style: GoogleFonts.inter(
                                  color: AppConstants.charcoal,
                                  fontWeight: FontWeight.bold,
                                  fontSize: 15,
                                ),
                              ),
                              subtitle: Text(
                                c.phone.isNotEmpty ? '+92 ${c.phone} • ${c.type}' : c.type,
                                style: GoogleFonts.inter(
                                  color: AppConstants.textMuted,
                                  fontSize: 12,
                                ),
                              ),
                              trailing: Column(
                                mainAxisAlignment: MainAxisAlignment.center,
                                crossAxisAlignment: CrossAxisAlignment.end,
                                children: [
                                  Text(
                                    balance.kind == BalanceKind.due ? 'Due Balance' : balance.label,
                                    style: GoogleFonts.inter(
                                      color: hasDue ? AppConstants.alertRed : AppConstants.deepEmerald,
                                      fontSize: 11,
                                      fontWeight: FontWeight.w600,
                                    ),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    balance.pkr,
                                    style: GoogleFonts.inter(
                                      color: hasDue ? AppConstants.alertRed : AppConstants.deepEmerald,
                                      fontWeight: FontWeight.bold,
                                      fontSize: 14,
                                    ),
                                  ),
                                ],
                              ),
                              onTap: () => _showCustomerActionsModal(c),
                            ),
                            ),
                          );
                        },
                      ),
                  ),
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton(
        onPressed: () => _showAddEditCustomerDialog(),
        backgroundColor: AppConstants.deepEmerald,
        elevation: 3,
        child: const Icon(Icons.person_add_alt_1, color: Colors.white, size: 26),
      ),
    );
  }

  Widget _buildFilterChip(String label, int index) {
    final isSelected = _activeFilter == index;
    Color bg = isSelected
        ? (index == 1 ? AppConstants.softRedChip : AppConstants.deepEmerald)
        : AppConstants.surfaceWhite;
    Color textColor = isSelected
        ? (index == 1 ? AppConstants.alertRed : Colors.white)
        : AppConstants.charcoal;

    return GestureDetector(
      onTap: () => setState(() => _activeFilter = index),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
        decoration: BoxDecoration(
          color: bg,
          borderRadius: BorderRadius.circular(20),
          border: Border.all(
            color: isSelected ? (index == 1 ? AppConstants.alertRed : AppConstants.deepEmerald) : AppConstants.softBorder,
          ),
        ),
        child: Text(
          label,
          style: GoogleFonts.inter(
            color: textColor,
            fontSize: 12,
            fontWeight: isSelected ? FontWeight.w600 : FontWeight.normal,
          ),
        ),
      ),
    );
  }
}
