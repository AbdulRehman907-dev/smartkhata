import 'dart:async';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import '../core/api_client.dart';
import '../core/constants.dart';
import '../models/product.dart';
import '../models/customer.dart';
import '../core/database_helper.dart';
import '../core/receipt_helper.dart';
import '../core/stock_rules.dart';

class PosScreen extends StatefulWidget {
  const PosScreen({super.key});

  @override
  State<PosScreen> createState() => _PosScreenState();
}

class _PosScreenState extends State<PosScreen> {
  List<Product> _availableProducts = [];
  List<Customer> _customers = [];
  final Map<String, double> _cartQuantities = {};
  final TextEditingController _searchController = TextEditingController();
  
  String _paymentMethod = 'cash'; // cash, credit, partial
  Customer? _selectedCustomer;
  double _discount = 0.0;
  double _amountPaidNow = 0.0;
  bool _isSubmitting = false;

  @override
  void initState() {
    super.initState();
    _loadData();
  }

  @override
  void dispose() {
    _searchController.dispose();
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
        });
        await DatabaseHelper.instance.saveProducts(prods);
        await DatabaseHelper.instance.saveCustomers(custs);
      }
    } catch (e) {
      // Offline fallback: cached data is already active
    }
  }

  double get _subtotal {
    double sum = 0.0;
    for (var prod in _availableProducts) {
      final qty = _cartQuantities[prod.id] ?? 0.0;
      if (qty > 0) {
        sum += (prod.sellingPrice * qty);
      }
    }
    return sum;
  }

  double get _total => (_subtotal - _discount).clamp(0.0, double.infinity);
  double get _totalAmount => _total;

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
        final custName = orderData['customer_name'] ?? 'Walk-in Customer';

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
                  '$orderId • Rs. ${total.toStringAsFixed(0)}',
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
                  child: const Text('New Sale (نئی فروخت)', style: TextStyle(color: AppConstants.textMuted, fontWeight: FontWeight.bold)),
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  Future<void> _submitOrder() async {
    if (_cartQuantities.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Cart is empty. Select products first.'), backgroundColor: AppConstants.alertRed),
      );
      return;
    }

    if ((_paymentMethod == 'credit' || _paymentMethod == 'partial') && _selectedCustomer == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Please select a customer for Khata credit ledger.'), backgroundColor: AppConstants.alertRed),
      );
      return;
    }

    // SRS: a partial payment is more than 0 and not more than the total.
    if (_paymentMethod == 'partial' && (_amountPaidNow <= 0 || _amountPaidNow > _totalAmount)) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Enter an amount paid now that is more than 0 and not more than the total.'), backgroundColor: AppConstants.alertRed),
      );
      return;
    }

    // Stock may have changed since the item went into the cart (another sale, a refresh):
    // say so here rather than queue a sale offline that the server will refuse.
    for (final prod in _availableProducts) {
      final problem = stockShortfall(prod, _cartQuantities[prod.id] ?? 0.0);
      if (problem != null) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('⚠️ $problem. Lower the quantity.'), backgroundColor: AppConstants.alertRed),
        );
        return;
      }
    }

    setState(() => _isSubmitting = true);

    final lineItems = <Map<String, dynamic>>[];
    for (var prod in _availableProducts) {
      final qty = _cartQuantities[prod.id] ?? 0.0;
      if (qty > 0) {
        lineItems.add({
          'product_id': prod.id,
          'product_name': prod.name,
          'unit_price': prod.sellingPrice,
          'quantity': qty,
          'line_total': prod.sellingPrice * qty,
        });
      }
    }

    final clientId = 'order_${DateTime.now().millisecondsSinceEpoch}';
    // Shown on the receipt until the server assigns the invoice number
    final orderId = 'PENDING-${DateTime.now().millisecondsSinceEpoch % 100000}';
    final amountPaid = _paymentMethod == 'cash' ? _totalAmount : (_paymentMethod == 'partial' ? _amountPaidNow : 0.0);
    final amountKhata = _paymentMethod == 'credit' ? _totalAmount : (_paymentMethod == 'partial' ? (_totalAmount - _amountPaidNow) : 0.0);

    final payload = {
      'id': orderId,
      'line_items': lineItems,
      'subtotal': _subtotal,
      'discount': _discount,
      'total_amount': _totalAmount,
      'payment_method': _paymentMethod,
      'customer_id': _selectedCustomer?.id,
      'customer_name': _selectedCustomer?.name ?? 'Walk-in Customer',
      'customer_phone': _selectedCustomer?.phone,
      'client_id': clientId,
      'amount_paid_now': amountPaid,
      'amount_added_to_khata': amountKhata,
      'created_at': DateTime.now().toIso8601String(),
    };

    try {
      final res = await ApiClient().post('/orders', payload);
      final saved = {...payload, ...Map<String, dynamic>.from(res as Map)};

      if (!mounted) return;
      setState(() {
        _cartQuantities.clear();
        _discount = 0.0;
        _amountPaidNow = 0.0;
        _isSubmitting = false;
      });
      _showReceiptDialog(saved);
      _loadData();
    } on ApiRefused catch (e) {
      // The server refused the sale (e.g. not enough stock, credit limit):
      // nothing was saved, so do not queue it or show a receipt.
      if (!mounted) return;
      setState(() => _isSubmitting = false);
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text('⚠️ ${e.message}'),
        backgroundColor: AppConstants.alertRed,
      ));
    } catch (_) {
      // No connection, timeout, dropped connection or a server/proxy error: keep the
      // sale on the phone with the same client_id, so a later sync cannot duplicate it.
      await _queueOffline(clientId, payload);
    }
  }

  /// No connection: save the sale on the phone; it syncs later (SRS FR-13).
  Future<void> _queueOffline(String clientId, Map<String, dynamic> payload) async {
    await DatabaseHelper.instance.queueOfflineOrder(clientId, jsonEncode(payload));
    if (!mounted) return;
    setState(() {
      _cartQuantities.clear();
      _isSubmitting = false;
    });
    _showReceiptDialog(payload);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppConstants.creamBg,
      appBar: AppBar(
        title: Text('New Sale & POS', style: GoogleFonts.instrumentSerif(color: AppConstants.charcoal, fontSize: 24, fontWeight: FontWeight.bold)),
        backgroundColor: AppConstants.creamBg,
        elevation: 0,
        iconTheme: const IconThemeData(color: AppConstants.charcoal),
      ),
      body: Column(
        children: [
          // Instant Search / Barcode Filter
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 8),
            child: TextField(
              controller: _searchController,
              onChanged: (_) => setState(() {}),
              decoration: InputDecoration(
                hintText: 'Search item or scan barcode / آئٹم تلاش کریں',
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
                    : const Icon(Icons.qr_code_scanner, color: AppConstants.textMuted),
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
            ),
          ),

          // Product Selector List
          Expanded(
            child: _filteredProducts.isEmpty
                ? Center(
                    child: Text(
                      _searchController.text.isNotEmpty ? 'No matching product found' : 'No products available',
                      style: const TextStyle(color: AppConstants.textMuted, fontSize: 16),
                    ),
                  )
                : ListView.builder(
                    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
                    itemCount: _filteredProducts.length,
                    itemBuilder: (ctx, idx) {
                      final prod = _filteredProducts[idx];
                      final qtyInCart = _cartQuantities[prod.id] ?? 0.0;
                      return Container(
                        margin: const EdgeInsets.only(bottom: 10),
                        decoration: BoxDecoration(
                          color: AppConstants.surfaceWhite,
                          borderRadius: BorderRadius.circular(16),
                          border: Border.all(color: AppConstants.softBorder),
                          boxShadow: [
                            BoxShadow(
                              color: Colors.black.withValues(alpha: 0.02),
                              blurRadius: 8,
                              offset: const Offset(0, 2),
                            ),
                          ],
                        ),
                        child: ListTile(
                          contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
                          title: Text(prod.name, style: const TextStyle(color: AppConstants.charcoal, fontWeight: FontWeight.bold, fontSize: 16)),
                          subtitle: Padding(
                            padding: const EdgeInsets.only(top: 4),
                            child: Text(
                              isOutOfStock(prod)
                                  ? 'Rs. ${prod.sellingPrice} | Out of stock'
                                  : 'Rs. ${prod.sellingPrice} | Stock: ${prod.currentStock} ${prod.unit}',
                              style: TextStyle(
                                  color: isOutOfStock(prod) ? AppConstants.alertRed : AppConstants.textMuted, fontSize: 13),
                            ),
                          ),
                          trailing: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              if (qtyInCart > 0)
                                IconButton(
                                  icon: const Icon(Icons.remove_circle_outline, color: AppConstants.alertRed, size: 24),
                                  onPressed: () {
                                    setState(() {
                                      if (qtyInCart > 1) {
                                        _cartQuantities[prod.id] = qtyInCart - 1;
                                      } else {
                                        _cartQuantities.remove(prod.id);
                                      }
                                    });
                                  },
                                ),
                              if (qtyInCart > 0)
                                Padding(
                                  padding: const EdgeInsets.symmetric(horizontal: 6),
                                  child: Text('${qtyInCart.toInt()}', style: const TextStyle(color: AppConstants.charcoal, fontWeight: FontWeight.bold, fontSize: 16)),
                                ),
                              IconButton(
                                icon: Icon(Icons.add_circle,
                                    color: canAddOne(qtyInCart, prod.currentStock) ? AppConstants.deepEmerald : AppConstants.textMuted,
                                    size: 28),
                                tooltip: canAddOne(qtyInCart, prod.currentStock) ? 'Add one' : 'No more in stock',
                                onPressed: () {
                                  // Never more in the cart than the stock on hand (it would only fail at Complete Sale).
                                  if (!canAddOne(qtyInCart, prod.currentStock)) {
                                    ScaffoldMessenger.of(context)
                                      ..hideCurrentSnackBar()
                                      ..showSnackBar(SnackBar(
                                        content: Text('⚠️ ${stockShortfall(prod, qtyInCart + 1)}'),
                                        backgroundColor: AppConstants.alertRed,
                                      ));
                                    return;
                                  }
                                  setState(() {
                                    _cartQuantities[prod.id] = qtyInCart + 1;
                                  });
                                },
                              ),
                            ],
                          ),
                        ),
                      );
                    },
                  ),
          ),

          // Order Checkout Box
          Container(
            padding: const EdgeInsets.all(20),
            decoration: BoxDecoration(
              color: AppConstants.surfaceWhite,
              borderRadius: const BorderRadius.vertical(top: Radius.circular(24)),
              border: Border.all(color: AppConstants.softBorder),
              boxShadow: [
                BoxShadow(
                  color: Colors.black.withValues(alpha: 0.06),
                  blurRadius: 16,
                  offset: const Offset(0, -4),
                ),
              ],
            ),
            child: SafeArea(
              top: false,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  // Payment Method Selector with Horizontal Scroll to prevent overflow
                  SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: Row(
                      children: [
                        const Text('Payment Mode: ', style: TextStyle(color: AppConstants.charcoal, fontWeight: FontWeight.bold, fontSize: 14)),
                        const SizedBox(width: 8),
                        ChoiceChip(
                          label: const Text('Cash'),
                          selected: _paymentMethod == 'cash',
                          selectedColor: AppConstants.softGreenChip,
                          labelStyle: TextStyle(
                            color: _paymentMethod == 'cash' ? AppConstants.deepEmerald : AppConstants.textMuted,
                            fontWeight: _paymentMethod == 'cash' ? FontWeight.bold : FontWeight.normal,
                          ),
                          onSelected: (val) => setState(() => _paymentMethod = 'cash'),
                        ),
                        const SizedBox(width: 8),
                        ChoiceChip(
                          label: const Text('Credit (Khata)'),
                          selected: _paymentMethod == 'credit',
                          selectedColor: AppConstants.softGreenChip,
                          labelStyle: TextStyle(
                            color: _paymentMethod == 'credit' ? AppConstants.deepEmerald : AppConstants.textMuted,
                            fontWeight: _paymentMethod == 'credit' ? FontWeight.bold : FontWeight.normal,
                          ),
                          onSelected: (val) => setState(() => _paymentMethod = 'credit'),
                        ),
                        const SizedBox(width: 8),
                        ChoiceChip(
                          label: const Text('Partial'),
                          selected: _paymentMethod == 'partial',
                          selectedColor: AppConstants.softGreenChip,
                          labelStyle: TextStyle(
                            color: _paymentMethod == 'partial' ? AppConstants.deepEmerald : AppConstants.textMuted,
                            fontWeight: _paymentMethod == 'partial' ? FontWeight.bold : FontWeight.normal,
                          ),
                          onSelected: (val) => setState(() => _paymentMethod = 'partial'),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 12),

                  // Customer Dropdown if Credit/Partial
                  if (_paymentMethod != 'cash')
                    Container(
                      margin: const EdgeInsets.only(bottom: 12),
                      padding: const EdgeInsets.symmetric(horizontal: 12),
                      decoration: BoxDecoration(
                        color: AppConstants.creamBg,
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(color: AppConstants.softBorder),
                      ),
                      child: DropdownButtonHideUnderline(
                        child: DropdownButton<Customer>(
                          dropdownColor: AppConstants.surfaceWhite,
                          hint: const Text('Select Khata Customer', style: TextStyle(color: AppConstants.textMuted)),
                          value: _selectedCustomer,
                          isExpanded: true,
                          items: _customers.map((c) {
                            return DropdownMenuItem(
                              value: c,
                              child: Text('${c.name} (${c.phone}) - Due: Rs. ${c.balanceDue}',
                                  style: const TextStyle(color: AppConstants.charcoal, fontSize: 14)),
                            );
                          }).toList(),
                          onChanged: (c) => setState(() => _selectedCustomer = c),
                        ),
                      ),
                    ),

                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      const Text('Subtotal:', style: TextStyle(color: AppConstants.textMuted, fontSize: 14)),
                      Text('Rs. $_subtotal', style: const TextStyle(color: AppConstants.charcoal, fontSize: 16, fontWeight: FontWeight.w600)),
                    ],
                  ),
                  const SizedBox(height: 4),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      const Text('Total Amount:', style: TextStyle(color: AppConstants.charcoal, fontWeight: FontWeight.bold, fontSize: 18)),
                      Text('Rs. $_total', style: GoogleFonts.instrumentSerif(color: AppConstants.mutedTerracotta, fontWeight: FontWeight.bold, fontSize: 24)),
                    ],
                  ),
                  const SizedBox(height: 16),

                  SizedBox(
                    width: double.infinity,
                    height: 52,
                    child: ElevatedButton(
                      onPressed: _isSubmitting ? null : _submitOrder,
                      style: ElevatedButton.styleFrom(
                        backgroundColor: AppConstants.deepEmerald,
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(12),
                        ),
                        elevation: 0,
                      ),
                      child: _isSubmitting
                          ? const CircularProgressIndicator(color: Colors.white)
                          : const Text('COMPLETE SALE', style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold, fontSize: 16, letterSpacing: 0.5)),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
