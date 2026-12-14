import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import '../core/api_client.dart';
import '../core/constants.dart';
import '../core/pk_time.dart';
import '../core/stock_rules.dart';

class ReportsScreen extends StatefulWidget {
  const ReportsScreen({super.key});

  @override
  State<ReportsScreen> createState() => _ReportsScreenState();
}

class _ReportsScreenState extends State<ReportsScreen> with SingleTickerProviderStateMixin {
  late TabController _tabController;
  Map<String, dynamic>? _summaryData;
  Map<String, dynamic>? _ledgerData;
  Map<String, dynamic>? _forecastData;
  String? _summaryError;
  String? _ledgerError;
  String? _forecastError;
  bool _isLoading = true;
  // Report period (SRS UC-12): today, this week, this month, or a custom range
  String _period = 'today';
  DateTimeRange? _custom;

  String _fmt(DateTime d) => '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

  DateTimeRange get _range {
    final now = DateTime.now();
    final today = DateTime(now.year, now.month, now.day);
    switch (_period) {
      case 'week':
        return DateTimeRange(start: today.subtract(Duration(days: today.weekday - 1)), end: today);
      case 'month':
        return DateTimeRange(start: DateTime(now.year, now.month, 1), end: today);
      case 'custom':
        return _custom ?? DateTimeRange(start: today, end: today);
      default:
        return DateTimeRange(start: today, end: today);
    }
  }

  Future<void> _choosePeriod(String p) async {
    if (p == 'custom') {
      final now = DateTime.now();
      final picked = await showDateRangePicker(
        context: context,
        firstDate: DateTime(now.year - 2),
        lastDate: now,
        initialDateRange: _custom ?? DateTimeRange(start: now.subtract(const Duration(days: 7)), end: now),
      );
      if (picked == null) return;
      _custom = picked;
    }
    setState(() => _period = p);
    _loadReportsData();
  }

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: 3, vsync: this);
    _loadReportsData();
  }

  /// Each tab loads on its own. One that fails shows why and never empties the others: on 8 Dec 2026 the live
  /// summary failed, and the cash book tab showed Rs. 0 although the cash book itself was fine.
  Future<void> _loadReportsData() async {
    setState(() => _isLoading = true);
    await Future.wait([_loadSummary(), _loadLedger(), _loadForecast()]);
    if (mounted) setState(() => _isLoading = false);
  }

  String _errorText(Object e) => e.toString().replaceAll(RegExp(r'\w*Exception: '), '');

  Future<void> _loadSummary() async {
    final r = _range;
    try {
      final data = await ApiClient().get('/reports/summary?start_date=${_fmt(r.start)}&end_date=${_fmt(r.end)}');
      if (mounted) {
        setState(() {
          _summaryData = Map<String, dynamic>.from(data as Map);
          _summaryError = null;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _summaryData = null;
          _summaryError = _errorText(e);
        });
      }
    }
  }

  Future<void> _loadLedger() async {
    try {
      final data = await ApiClient().get('/cashbook/ledger');
      if (mounted) {
        setState(() {
          _ledgerData = Map<String, dynamic>.from(data as Map);
          _ledgerError = null;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _ledgerData = null;
          _ledgerError = _errorText(e);
        });
      }
    }
  }

  Future<void> _loadForecast() async {
    try {
      final data = await ApiClient().get('/forecast');
      if (mounted) {
        setState(() {
          _forecastData = Map<String, dynamic>.from(data as Map);
          _forecastError = null;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _forecastData = null;
          _forecastError = _errorText(e);
        });
      }
    }
  }

  Widget _loadError(String what, String error) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.cloud_off, color: AppConstants.alertRed, size: 40),
            const SizedBox(height: 12),
            Text('Could not load the $what.',
                textAlign: TextAlign.center,
                style: const TextStyle(color: AppConstants.charcoal, fontWeight: FontWeight.bold, fontSize: 15)),
            const SizedBox(height: 6),
            Text(error, textAlign: TextAlign.center, style: const TextStyle(color: AppConstants.textMuted, fontSize: 12)),
            const SizedBox(height: 14),
            ElevatedButton(
              onPressed: _loadReportsData,
              style: ElevatedButton.styleFrom(backgroundColor: AppConstants.deepEmerald),
              child: const Text('TRY AGAIN', style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold)),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppConstants.creamBg,
      appBar: AppBar(
        title: Text('Reports & AI Insights', style: GoogleFonts.instrumentSerif(color: AppConstants.charcoal, fontSize: 24, fontWeight: FontWeight.bold)),
        backgroundColor: AppConstants.creamBg,
        elevation: 0,
        iconTheme: const IconThemeData(color: AppConstants.charcoal),
        bottom: TabBar(
          controller: _tabController,
          indicatorColor: AppConstants.deepEmerald,
          indicatorWeight: 3,
          labelColor: AppConstants.deepEmerald,
          unselectedLabelColor: AppConstants.textMuted,
          labelStyle: const TextStyle(fontWeight: FontWeight.bold, fontSize: 13),
          tabs: const [
            Tab(text: 'SUMMARY'),
            Tab(text: 'CASH BOOK'),
            Tab(text: 'AI FORECAST'),
          ],
        ),
      ),
      body: _isLoading
          ? const Center(child: CircularProgressIndicator(color: AppConstants.deepEmerald))
          : TabBarView(
              controller: _tabController,
              children: [
                _buildSummaryTab(),
                _buildCashbookTab(),
                _buildForecastTab(),
              ],
            ),
    );
  }

  Widget _buildSummaryTab() {
    if (_summaryError != null) return _loadError('summary', _summaryError!);
    if (_summaryData == null) return const Center(child: Text('No summary data available', style: TextStyle(color: AppConstants.textMuted)));
    final r = _range;
    return SingleChildScrollView(
      padding: const EdgeInsets.all(16),
      child: Column(
        children: [
          Wrap(
            spacing: 8,
            children: [
              for (final p in const [['today', 'Today'], ['week', 'This week'], ['month', 'This month'], ['custom', 'Custom...']])
                ChoiceChip(
                  label: Text(p[1]),
                  selected: _period == p[0],
                  selectedColor: AppConstants.softGreenChip,
                  onSelected: (_) => _choosePeriod(p[0]),
                ),
            ],
          ),
          const SizedBox(height: 6),
          Text('${_fmt(r.start)}  →  ${_fmt(r.end)}', style: const TextStyle(color: AppConstants.textMuted, fontSize: 12)),
          const SizedBox(height: 6),
          _buildSummaryRow('Returns:', 'Rs. ${_summaryData!['total_returns'] ?? 0}', AppConstants.textMuted),
          _buildSummaryRow('Total Revenue (net of returns):', 'Rs. ${_summaryData!['total_revenue']}', AppConstants.charcoal),
          _buildSummaryRow('Cost of Goods Sold (COGS):', 'Rs. ${_summaryData!['cost_of_goods_sold']}', AppConstants.textMuted),
          _buildSummaryRow('Gross Profit:', 'Rs. ${_summaryData!['gross_profit']}', AppConstants.deepEmerald),
          _buildSummaryRow('Total Expenses:', 'Rs. ${_summaryData!['total_expenses']}', AppConstants.alertRed),
          const SizedBox(height: 8),
          const Divider(color: AppConstants.softBorder, thickness: 1.5),
          const SizedBox(height: 8),
          _buildSummaryRow('NET PROFIT:', 'Rs. ${_summaryData!['net_profit']}', AppConstants.mutedTerracotta, isBold: true),
        ],
      ),
    );
  }

  Widget _buildSummaryRow(String label, String value, Color valColor, {bool isBold = false}) {
    return Container(
      margin: const EdgeInsets.symmetric(vertical: 6),
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      decoration: BoxDecoration(
        color: AppConstants.surfaceWhite,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: isBold ? AppConstants.mutedTerracotta : AppConstants.softBorder, width: isBold ? 1.5 : 1),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.02),
            blurRadius: 6,
            offset: const Offset(0, 2),
          ),
        ],
      ),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(label, style: TextStyle(color: AppConstants.charcoal, fontWeight: isBold ? FontWeight.bold : FontWeight.w500, fontSize: isBold ? 16 : 14)),
          Text(value, style: TextStyle(color: valColor, fontWeight: FontWeight.bold, fontSize: isBold ? 20 : 15)),
        ],
      ),
    );
  }

  Widget _buildCashbookTab() {
    if (_ledgerError != null) return _loadError('cash book', _ledgerError!);
    final entries = (_ledgerData?['entries'] as List?) ?? [];
    final wallets = (_ledgerData?['wallet_balances'] as Map<String, dynamic>?) ?? {
      'cash': 0.0,
      'jazzcash': 0.0,
      'easypaisa': 0.0,
      'nayapay': 0.0,
      'bank': 0.0,
    };

    final walletConfigs = [
      {'name': 'Cash', 'key': 'cash', 'icon': Icons.payments_outlined, 'color': const Color(0xFF10B981)},
      {'name': 'JazzCash', 'key': 'jazzcash', 'icon': Icons.phone_android, 'color': const Color(0xFFF59E0B)},
      {'name': 'Easypaisa', 'key': 'easypaisa', 'icon': Icons.smartphone, 'color': const Color(0xFFEA580C)},
      {'name': 'NayaPay', 'key': 'nayapay', 'icon': Icons.credit_card, 'color': const Color(0xFF6366F1)},
      {'name': 'Bank', 'key': 'bank', 'icon': Icons.account_balance, 'color': const Color(0xFF0D9488)},
    ];

    return Column(
      children: [
        // Multi-Account Financial Tracking Horizontal Strip (Slide 6)
        Container(
          height: 98,
          margin: const EdgeInsets.only(top: 12, bottom: 4),
          child: ListView.builder(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 12),
            itemCount: walletConfigs.length,
            itemBuilder: (ctx, i) {
              final w = walletConfigs[i];
              final balance = wallets[w['key']] ?? 0.0;
              final Color color = w['color'] as Color;
              return Container(
                width: 140,
                margin: const EdgeInsets.symmetric(horizontal: 4, vertical: 4),
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: AppConstants.surfaceWhite,
                  borderRadius: BorderRadius.circular(14),
                  border: Border.all(color: AppConstants.softBorder),
                  boxShadow: [
                    BoxShadow(
                      color: Colors.black.withValues(alpha: 0.02),
                      blurRadius: 4,
                      offset: const Offset(0, 2),
                    ),
                  ],
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Flexible(
                          // A large phone font must not push the icon out of the card
                          child: Text(
                            w['name'] as String,
                            overflow: TextOverflow.ellipsis,
                            style: GoogleFonts.inter(
                              color: AppConstants.charcoal,
                              fontSize: 12,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                        ),
                        Icon(w['icon'] as IconData, color: color, size: 18),
                      ],
                    ),
                    Text(
                      'Rs. ${balance.toStringAsFixed(0)}',
                      style: GoogleFonts.inter(
                        color: color,
                        fontSize: 14,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ],
                ),
              );
            },
          ),
        ),

        // Ledger list
        Expanded(
          child: entries.isEmpty
              ? const Center(child: Text('No cashbook entries found', style: TextStyle(color: AppConstants.textMuted)))
              : ListView.builder(
                  padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
                  itemCount: entries.length,
                  itemBuilder: (ctx, idx) {
                    final e = entries[idx];
                    final isInflow = e['type'] == 'inflow';
                    final method = (e['payment_method'] ?? 'cash').toString().toUpperCase();
                    return Container(
                      margin: const EdgeInsets.only(bottom: 8),
                      decoration: BoxDecoration(
                        color: AppConstants.surfaceWhite,
                        borderRadius: BorderRadius.circular(16),
                        border: Border.all(color: AppConstants.softBorder),
                      ),
                      child: ListTile(
                        leading: CircleAvatar(
                          backgroundColor: isInflow ? AppConstants.softGreenChip : AppConstants.softRedChip,
                          child: Icon(isInflow ? Icons.arrow_downward : Icons.arrow_upward, color: isInflow ? AppConstants.deepEmerald : AppConstants.alertRed),
                        ),
                        title: Text(e['description'] ?? 'Cash Entry', style: const TextStyle(color: AppConstants.charcoal, fontWeight: FontWeight.bold)),
                        subtitle: Text('${pakistanDate(e['date'])} • $method', style: const TextStyle(color: AppConstants.textMuted, fontSize: 12)),
                        trailing: Column(
                          mainAxisAlignment: MainAxisAlignment.center,
                          crossAxisAlignment: CrossAxisAlignment.end,
                          children: [
                            Text('${isInflow ? "+" : "-"} Rs. ${e['amount']}', style: TextStyle(color: isInflow ? AppConstants.deepEmerald : AppConstants.alertRed, fontWeight: FontWeight.bold, fontSize: 14)),
                            Text('Bal: Rs. ${e['running_balance']}', style: const TextStyle(color: AppConstants.textMuted, fontSize: 11)),
                          ],
                        ),
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }

  Widget _buildForecastTab() {
    if (_forecastError != null) return _loadError('forecast', _forecastError!);
    final forecasts = (_forecastData?['forecasts'] as List?) ?? [];
    if (forecasts.isEmpty) {
      return const Center(child: Text('No forecast data available', style: TextStyle(color: AppConstants.textMuted)));
    }
    return ListView.builder(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
      itemCount: forecasts.length,
      itemBuilder: (ctx, idx) {
        final f = forecasts[idx];
        final needsRestock = f['needs_restock'] == true;
        return Container(
          margin: const EdgeInsets.only(bottom: 8),
          decoration: BoxDecoration(
            color: AppConstants.surfaceWhite,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: AppConstants.softBorder),
          ),
          child: ListTile(
            title: Text(f['product_name'] ?? 'Product', style: const TextStyle(color: AppConstants.charcoal, fontWeight: FontWeight.bold)),
            subtitle: Text(
              'Stock: ${formatQty((f['current_stock'] as num?) ?? 0)} | 7-Day Demand: ${formatQty((f['predicted_7day_demand'] as num?) ?? 0)}',
              style: const TextStyle(color: AppConstants.textMuted, fontSize: 12),
            ),
            trailing: needsRestock
                ? Chip(
                    backgroundColor: AppConstants.softRedChip,
                    side: BorderSide.none,
                    label: Text('RESTOCK +${f['suggested_reorder_qty']}', style: const TextStyle(color: AppConstants.alertRed, fontWeight: FontWeight.bold, fontSize: 11)),
                  )
                : const Chip(
                    backgroundColor: AppConstants.softGreenChip,
                    side: BorderSide.none,
                    label: Text('STOCK OK', style: TextStyle(color: AppConstants.deepEmerald, fontWeight: FontWeight.bold, fontSize: 11)),
                  ),
          ),
        );
      },
    );
  }
}
