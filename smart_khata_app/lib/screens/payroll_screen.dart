import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:intl/intl.dart';
import '../core/api_client.dart';
import '../core/constants.dart';
import '../core/payroll_view.dart';

/// Monthly payroll (SRS UC-07, FR-07): calculate → finalize (locks the month) → mark each salary
/// paid from a wallet: one at a time, all that are left, or by voice ("Bilal ki tankhwah de do"),
/// which pays the same finalized line. A finalized month can be reopened until a salary in it is paid.
class PayrollScreen extends StatefulWidget {
  const PayrollScreen({super.key});

  @override
  State<PayrollScreen> createState() => _PayrollScreenState();
}

class _PayrollScreenState extends State<PayrollScreen> {
  Map<String, dynamic>? _payrollRun;
  bool _isLoading = false;
  DateTime _month = DateTime(DateTime.now().year, DateTime.now().month);

  String get _monthKey => DateFormat('yyyy-MM').format(_month);
  String get _status => (_payrollRun?['status'] ?? (_payrollRun?['paid'] == true ? 'paid' : 'calculated')).toString();

  @override
  void initState() {
    super.initState();
    _loadExisting();
  }

  void _snack(String msg, {bool error = false}) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      content: Text(msg),
      backgroundColor: error ? AppConstants.alertRed : AppConstants.deepEmerald,
    ));
  }

  String _err(Object e) => e.toString().replaceAll(RegExp(r'\w*Exception: '), '');

  String _rs(dynamic v) => 'Rs. ${NumberFormat('#,##0.##').format((v ?? 0) as num)}';

  Future<void> _loadExisting() async {
    setState(() => _isLoading = true);
    try {
      final runs = await ApiClient().get('/payroll');
      Map<String, dynamic>? match;
      if (runs is List) {
        for (final r in runs) {
          if (r is Map && r['month'] == _monthKey) {
            match = Map<String, dynamic>.from(r);
            break;
          }
        }
      }
      if (mounted) setState(() => _payrollRun = match);
    } catch (_) {
      // Payroll needs a connection (SRS Table 4.17)
    }
    if (mounted) setState(() => _isLoading = false);
  }

  Future<void> _call(Future<dynamic> Function() action, String success) async {
    setState(() => _isLoading = true);
    try {
      final data = await action();
      if (mounted && data is Map) setState(() => _payrollRun = Map<String, dynamic>.from(data));
      _snack(success);
    } catch (e) {
      _snack(_err(e), error: true);
    }
    if (mounted) setState(() => _isLoading = false);
  }

  Future<void> _generate() => _call(
        () => ApiClient().post('/payroll/generate', {'month': _monthKey}),
        'Salaries calculated for $_monthKey',
      );

  Future<void> _finalize() => _call(
        () => ApiClient().post('/payroll/${_payrollRun!['id']}/finalize', {}),
        'Month finalized — attendance for $_monthKey is now locked',
      );

  Future<void> _reopen() => _call(
        () => ApiClient().post('/payroll/${_payrollRun!['id']}/reopen', {}),
        'Month reopened',
      );

  Future<String?> _chooseWallet(String title) => showDialog<String>(
        context: context,
        builder: (ctx) => SimpleDialog(
          title: Text(title),
          children: [
            for (final w in const ['cash', 'jazzcash', 'easypaisa', 'bank'])
              SimpleDialogOption(
                onPressed: () => Navigator.pop(ctx, w),
                child: Text(w.toUpperCase(), style: const TextStyle(fontWeight: FontWeight.w600)),
              ),
          ],
        ),
      );

  /// One employee's salary, at the finalized amount (UC-07 step 4).
  Future<void> _payLine(Map line) async {
    final name = line['employee_name'];
    final wallet = await _chooseWallet("Pay $name's salary from");
    if (wallet == null) return;
    await _call(
      () => ApiClient().post('/payroll/${_payrollRun!['id']}/lines/${line['employee_id']}/pay', {'wallet': wallet}),
      "$name's salary paid from ${wallet.toUpperCase()} and posted to the cash book",
    );
  }

  /// Every salary of the month not paid yet; one already paid (here or by voice) is never paid again.
  Future<void> _pay(PayrollProgress progress) async {
    final wallet = await _chooseWallet(progress.anyPaid ? 'Pay the remaining salaries from' : 'Pay all salaries from');
    if (wallet == null) return;
    await _call(
      () => ApiClient().post('/payroll/${_payrollRun!['id']}/pay', {'wallet': wallet}),
      'Salaries paid from ${wallet.toUpperCase()} and posted to the cash book',
    );
  }

  void _changeMonth(int delta) {
    setState(() {
      _month = DateTime(_month.year, _month.month + delta);
      _payrollRun = null;
    });
    _loadExisting();
  }

  Widget _statusChip() {
    final colors = {
      'calculated': AppConstants.mutedTerracotta,
      'finalized': const Color(0xFF2563EB),
      'paid': AppConstants.deepEmerald,
    };
    return Chip(
      label: Text(_status.toUpperCase(), style: const TextStyle(color: Colors.white, fontWeight: FontWeight.bold, fontSize: 11)),
      backgroundColor: colors[_status] ?? AppConstants.textMuted,
    );
  }

  List<Widget> _actions(PayrollProgress progress) {
    Widget btn(String label, VoidCallback? onTap, {Color? color}) => Padding(
          padding: const EdgeInsets.only(left: 6),
          child: ElevatedButton(
            onPressed: onTap,
            style: ElevatedButton.styleFrom(
              backgroundColor: color ?? AppConstants.deepEmerald,
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
              elevation: 0,
            ),
            child: Text(label, style: const TextStyle(color: Colors.white, fontWeight: FontWeight.bold, fontSize: 12)),
          ),
        );
    switch (_status) {
      case 'calculated':
        return [btn('FINALIZE', _finalize, color: const Color(0xFF2563EB))];
      case 'finalized':
        // A month with a salary paid in it is not reopened: recalculating would forget the payment.
        return [
          if (!progress.anyPaid) btn('REOPEN', _reopen, color: AppConstants.textMuted),
          btn(progress.anyPaid ? 'PAY REST' : 'PAY ALL', () => _pay(progress)),
        ];
      default:
        return [btn('PAID', null, color: AppConstants.textMuted)];
    }
  }

  @override
  Widget build(BuildContext context) {
    final lines = (_payrollRun?['lines'] as List?) ?? const [];
    final progress = PayrollProgress.of(lines);
    final unmarked = lines.where((l) => ((l['unmarked_days'] ?? 0) as num) > 0).toList();
    return Scaffold(
      backgroundColor: AppConstants.creamBg,
      appBar: AppBar(
        title: Text('Payroll HR & Salaries', style: GoogleFonts.instrumentSerif(color: AppConstants.charcoal, fontSize: 24, fontWeight: FontWeight.bold)),
        backgroundColor: AppConstants.creamBg,
        elevation: 0,
        iconTheme: const IconThemeData(color: AppConstants.charcoal),
      ),
      body: Column(
        children: [
          Container(
            margin: const EdgeInsets.all(16),
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 8),
            decoration: BoxDecoration(
              color: AppConstants.surfaceWhite,
              borderRadius: BorderRadius.circular(16),
              border: Border.all(color: AppConstants.softBorder),
            ),
            child: Row(
              children: [
                IconButton(icon: const Icon(Icons.chevron_left), onPressed: () => _changeMonth(-1)),
                Expanded(
                  child: Text(DateFormat('MMMM yyyy').format(_month),
                      textAlign: TextAlign.center,
                      style: const TextStyle(color: AppConstants.charcoal, fontSize: 16, fontWeight: FontWeight.bold)),
                ),
                IconButton(icon: const Icon(Icons.chevron_right), onPressed: () => _changeMonth(1)),
                if (_payrollRun == null || _status == 'calculated')
                  ElevatedButton.icon(
                    onPressed: _isLoading ? null : _generate,
                    icon: const Icon(Icons.calculate, color: Colors.white, size: 18),
                    label: Text(_payrollRun == null ? 'CALCULATE' : 'RECALCULATE',
                        style: const TextStyle(color: Colors.white, fontWeight: FontWeight.bold, fontSize: 12)),
                    style: ElevatedButton.styleFrom(
                      backgroundColor: AppConstants.deepEmerald,
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                      elevation: 0,
                    ),
                  ),
              ],
            ),
          ),
          Expanded(
            child: _isLoading
                ? const Center(child: CircularProgressIndicator(color: AppConstants.deepEmerald))
                : _payrollRun == null
                    ? const Center(child: Text('Tap CALCULATE to work out salaries for this month.', style: TextStyle(color: AppConstants.textMuted)))
                    : Column(
                        children: [
                          Container(
                            padding: const EdgeInsets.all(16),
                            margin: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
                            decoration: BoxDecoration(
                              color: AppConstants.surfaceWhite,
                              borderRadius: BorderRadius.circular(16),
                              border: Border.all(color: AppConstants.mutedTerracotta, width: 1.5),
                            ),
                            child: Row(
                              children: [
                                Expanded(
                                  child: Column(
                                    crossAxisAlignment: CrossAxisAlignment.start,
                                    children: [
                                      _statusChip(),
                                      const Text('Total payout', style: TextStyle(color: AppConstants.textMuted, fontSize: 13)),
                                      Text(_rs(_payrollRun!['total_payout']),
                                          style: GoogleFonts.instrumentSerif(color: AppConstants.mutedTerracotta, fontSize: 26, fontWeight: FontWeight.bold)),
                                      if (progress.anyPaid && !progress.allPaid)
                                        Text('${_rs(progress.paidAmount)} paid • ${_rs(progress.toPay)} to pay',
                                            style: const TextStyle(color: AppConstants.charcoal, fontSize: 12, fontWeight: FontWeight.w600)),
                                      if (progress.paidFrom != null)
                                        Text('Paid from ${progress.paidFrom}',
                                            style: const TextStyle(color: AppConstants.textMuted, fontSize: 12)),
                                    ],
                                  ),
                                ),
                                ..._actions(progress),
                              ],
                            ),
                          ),
                          if (_status == 'calculated' && unmarked.isNotEmpty)
                            Container(
                              margin: const EdgeInsets.fromLTRB(16, 8, 16, 0),
                              padding: const EdgeInsets.all(12),
                              decoration: BoxDecoration(
                                color: AppConstants.softRedChip,
                                borderRadius: BorderRadius.circular(12),
                              ),
                              child: Text(
                                '⚠️ Mark attendance (or Off) for every day before finalizing: '
                                '${unmarked.map((l) => '${l['employee_name']} (${l['unmarked_days']} days)').join(', ')}',
                                style: const TextStyle(color: AppConstants.alertRed, fontSize: 12),
                              ),
                            ),
                          const SizedBox(height: 8),
                          Expanded(
                            child: ListView.builder(
                              padding: const EdgeInsets.symmetric(horizontal: 16),
                              itemCount: lines.length,
                              itemBuilder: (ctx, idx) {
                                final line = lines[idx];
                                return Container(
                                  margin: const EdgeInsets.only(bottom: 8),
                                  decoration: BoxDecoration(
                                    color: AppConstants.surfaceWhite,
                                    borderRadius: BorderRadius.circular(16),
                                    border: Border.all(color: AppConstants.softBorder),
                                  ),
                                  child: ListTile(
                                    title: Text(line['employee_name'], style: const TextStyle(color: AppConstants.charcoal, fontWeight: FontWeight.bold)),
                                    subtitle: Text(
                                      '${line['salary_type'].toString().toUpperCase()} • Present ${line['present_days'] ?? line['days_worked']} • '
                                      'Half ${line['half_days']} • Absent ${line['absence_days']} • '
                                      'Leave ${line['paid_leave_days'] ?? line['leave_days']} paid / ${line['unpaid_leave_days'] ?? 0} unpaid • '
                                      'Off ${line['off_days'] ?? 0}',
                                      style: const TextStyle(color: AppConstants.textMuted, fontSize: 11),
                                    ),
                                    trailing: Column(
                                      mainAxisSize: MainAxisSize.min,
                                      mainAxisAlignment: MainAxisAlignment.center,
                                      crossAxisAlignment: CrossAxisAlignment.end,
                                      children: [
                                        Text(
                                          _rs(line['calculated_salary']),
                                          style: const TextStyle(color: AppConstants.deepEmerald, fontWeight: FontWeight.bold, fontSize: 16),
                                        ),
                                        if (paidLabel(line) != null)
                                          Text(paidLabel(line)!,
                                              style: const TextStyle(color: AppConstants.deepEmerald, fontSize: 10, fontWeight: FontWeight.bold))
                                        else if (_status == 'finalized')
                                          TextButton(
                                            onPressed: () => _payLine(line),
                                            style: TextButton.styleFrom(
                                              minimumSize: const Size(0, 26),
                                              padding: const EdgeInsets.symmetric(horizontal: 10),
                                              tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                                              visualDensity: VisualDensity.compact,
                                            ),
                                            child: const Text('PAY',
                                                style: TextStyle(color: AppConstants.deepEmerald, fontWeight: FontWeight.bold, fontSize: 12)),
                                          ),
                                      ],
                                    ),
                                  ),
                                );
                              },
                            ),
                          ),
                        ],
                      ),
          ),
        ],
      ),
    );
  }
}
