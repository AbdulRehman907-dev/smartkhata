import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import '../core/api_client.dart';
import '../core/constants.dart';

/// Employees & accounts (SRS UC-13, FR-15): add, edit, deactivate employees
/// and create, reset, or disable their logins. Owner only; needs a connection.
class EmployeesScreen extends StatefulWidget {
  const EmployeesScreen({super.key});

  @override
  State<EmployeesScreen> createState() => _EmployeesScreenState();
}

class _EmployeesScreenState extends State<EmployeesScreen> {
  List<Map<String, dynamic>> _employees = [];
  bool _loading = true;
  bool _showInactive = false;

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
    setState(() => _loading = true);
    try {
      final data = await ApiClient().get('/employees');
      if (mounted && data is List) {
        setState(() => _employees = data.map((e) => Map<String, dynamic>.from(e as Map)).toList());
      }
    } catch (e) {
      _snack(_err(e), error: true);
    }
    if (mounted) setState(() => _loading = false);
  }

  Future<void> _run(Future<dynamic> Function() action, String success) async {
    try {
      await action();
      _snack(success);
    } catch (e) {
      _snack(_err(e), error: true);
    }
    await _load();
  }

  /// Add or edit form. Returns the field values, or null when cancelled.
  Future<Map<String, dynamic>?> _employeeForm({Map<String, dynamic>? emp}) async {
    final name = TextEditingController(text: emp?['name'] ?? '');
    final phone = TextEditingController(text: emp?['phone'] ?? '');
    final role = TextEditingController(text: emp?['role_title'] ?? 'Cashier');
    final rate = TextEditingController(text: emp == null ? '' : '${emp['salary_rate']}');
    final casual = TextEditingController(text: '${emp?['casual_leave_quota'] ?? 12}');
    final sick = TextEditingController(text: '${emp?['sick_leave_quota'] ?? 8}');
    final username = TextEditingController();
    final password = TextEditingController();
    String salaryType = (emp?['salary_type'] ?? 'monthly').toString();
    bool createLogin = false;

    return showDialog<Map<String, dynamic>>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setD) => AlertDialog(
          title: Text(emp == null ? 'Add employee' : 'Edit ${emp['name']}'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(controller: name, decoration: const InputDecoration(labelText: 'Name')),
                TextField(controller: phone, keyboardType: TextInputType.phone, decoration: const InputDecoration(labelText: 'Phone')),
                TextField(controller: role, decoration: const InputDecoration(labelText: 'Job title (e.g. Cashier)')),
                DropdownButtonFormField<String>(
                  initialValue: salaryType,
                  decoration: const InputDecoration(labelText: 'Salary type'),
                  items: const [
                    DropdownMenuItem(value: 'monthly', child: Text('Monthly salary')),
                    DropdownMenuItem(value: 'daily', child: Text('Daily wage')),
                  ],
                  onChanged: (v) => setD(() => salaryType = v ?? salaryType),
                ),
                TextField(
                  controller: rate,
                  keyboardType: TextInputType.number,
                  decoration: InputDecoration(labelText: salaryType == 'monthly' ? 'Monthly salary (Rs.)' : 'Daily rate (Rs.)'),
                ),
                Row(children: [
                  Expanded(child: TextField(controller: casual, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Casual leave / year'))),
                  const SizedBox(width: 8),
                  Expanded(child: TextField(controller: sick, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Sick leave / year'))),
                ]),
                if (emp == null) ...[
                  const SizedBox(height: 8),
                  CheckboxListTile(
                    contentPadding: EdgeInsets.zero,
                    value: createLogin,
                    onChanged: (v) => setD(() => createLogin = v ?? false),
                    title: const Text('Create a login for this employee'),
                  ),
                  if (createLogin) ...[
                    TextField(controller: username, decoration: const InputDecoration(labelText: 'Username')),
                    TextField(controller: password, obscureText: true, decoration: const InputDecoration(labelText: 'Password (min 8 characters)')),
                  ],
                ],
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('CANCEL')),
            ElevatedButton(
              onPressed: () {
                final r = double.tryParse(rate.text.trim());
                if (name.text.trim().isEmpty || r == null || r < 0) {
                  ScaffoldMessenger.of(ctx).showSnackBar(const SnackBar(content: Text('Enter a name and a valid salary.')));
                  return;
                }
                Navigator.pop(ctx, {
                  'name': name.text.trim(),
                  'phone': phone.text.trim(),
                  'role_title': role.text.trim().isEmpty ? 'Helper' : role.text.trim(),
                  'salary_type': salaryType,
                  'salary_rate': r,
                  'casual_leave_quota': int.tryParse(casual.text.trim()) ?? 12,
                  'sick_leave_quota': int.tryParse(sick.text.trim()) ?? 8,
                  if (emp == null && createLogin) ...{
                    'create_login': true,
                    'username': username.text.trim(),
                    'password': password.text,
                  },
                });
              },
              child: const Text('SAVE'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _add() async {
    final data = await _employeeForm();
    if (data == null) return;
    await _run(() => ApiClient().post('/employees', data), '${data['name']} added');
  }

  Future<void> _edit(Map<String, dynamic> emp) async {
    final data = await _employeeForm(emp: emp);
    if (data == null) return;
    await _run(() => ApiClient().put('/employees/${emp['id']}', data), 'Saved');
  }

  Future<void> _login(Map<String, dynamic> emp) async {
    final hasLogin = emp['username'] != null;
    final username = TextEditingController();
    final password = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(hasLogin ? 'Reset password for ${emp['username']}' : 'Create login for ${emp['name']}'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (!hasLogin) TextField(controller: username, decoration: const InputDecoration(labelText: 'Username')),
            TextField(controller: password, obscureText: true, decoration: const InputDecoration(labelText: 'New password (min 8 characters)')),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('CANCEL')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('SAVE')),
        ],
      ),
    );
    if (ok != true) return;
    await _run(
      () => ApiClient().post('/employees/${emp['id']}/login', {
        if (!hasLogin) 'username': username.text.trim(),
        'password': password.text,
      }),
      hasLogin ? 'Password reset' : 'Login created',
    );
  }

  Future<void> _toggleActive(Map<String, dynamic> emp) async {
    final active = emp['active'] != false;
    if (active) {
      final ok = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text('Deactivate ${emp['name']}?'),
          content: const Text('They will be left out of future payroll and their login will stop working immediately. You can reactivate them later.'),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('CANCEL')),
            ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('DEACTIVATE')),
          ],
        ),
      );
      if (ok != true) return;
    }
    await _run(
      () => ApiClient().post('/employees/${emp['id']}/${active ? 'deactivate' : 'activate'}', {}),
      active ? '${emp['name']} deactivated' : '${emp['name']} reactivated',
    );
  }

  @override
  Widget build(BuildContext context) {
    final list = _employees.where((e) => _showInactive || e['active'] != false).toList();
    return Scaffold(
      backgroundColor: AppConstants.creamBg,
      appBar: AppBar(
        title: Text('Employees (ملازمین)', style: GoogleFonts.instrumentSerif(color: AppConstants.charcoal, fontSize: 24, fontWeight: FontWeight.bold)),
        backgroundColor: AppConstants.creamBg,
        elevation: 0,
        iconTheme: const IconThemeData(color: AppConstants.charcoal),
        actions: [
          TextButton(
            onPressed: () => setState(() => _showInactive = !_showInactive),
            child: Text(_showInactive ? 'HIDE INACTIVE' : 'SHOW INACTIVE'),
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _add,
        backgroundColor: AppConstants.deepEmerald,
        icon: const Icon(Icons.person_add, color: Colors.white),
        label: const Text('ADD EMPLOYEE', style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold)),
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator(color: AppConstants.deepEmerald))
          : RefreshIndicator(
              onRefresh: _load,
              child: list.isEmpty
                  ? ListView(children: const [Padding(padding: EdgeInsets.all(32), child: Center(child: Text('No employees yet. Tap ADD EMPLOYEE.')))])
                  : ListView.builder(
                      padding: const EdgeInsets.fromLTRB(16, 8, 16, 100),
                      itemCount: list.length,
                      itemBuilder: (ctx, i) {
                        final e = list[i];
                        final active = e['active'] != false;
                        return Card(
                          elevation: 0,
                          color: active ? AppConstants.surfaceWhite : AppConstants.softBorder,
                          margin: const EdgeInsets.only(bottom: 8),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(14),
                            side: const BorderSide(color: AppConstants.softBorder),
                          ),
                          child: ListTile(
                            leading: CircleAvatar(
                              backgroundColor: AppConstants.softGreenChip,
                              child: Text((e['name'] ?? '?').toString().substring(0, 1).toUpperCase(),
                                  style: const TextStyle(color: AppConstants.deepEmerald, fontWeight: FontWeight.bold)),
                            ),
                            title: Text('${e['name']}${active ? '' : '  (inactive)'}', style: const TextStyle(fontWeight: FontWeight.bold)),
                            subtitle: Text(
                              '${e['role_title']} • ${e['salary_type'] == 'daily' ? 'Rs. ${e['salary_rate']}/day' : 'Rs. ${e['salary_rate']}/month'}\n'
                              'Leave left: casual ${e['remaining_casual_leaves']}, sick ${e['remaining_sick_leaves']} • '
                              '${e['username'] != null ? 'Login: ${e['username']}' : 'No login'}',
                              style: const TextStyle(fontSize: 12),
                            ),
                            isThreeLine: true,
                            trailing: PopupMenuButton<String>(
                              onSelected: (v) {
                                if (v == 'edit') _edit(e);
                                if (v == 'login') _login(e);
                                if (v == 'active') _toggleActive(e);
                              },
                              itemBuilder: (_) => [
                                const PopupMenuItem(value: 'edit', child: Text('Edit details')),
                                PopupMenuItem(value: 'login', child: Text(e['username'] != null ? 'Reset password' : 'Create login')),
                                PopupMenuItem(value: 'active', child: Text(active ? 'Deactivate' : 'Reactivate')),
                              ],
                            ),
                          ),
                        );
                      },
                    ),
            ),
    );
  }
}
