import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:google_fonts/google_fonts.dart';

import 'api_client.dart';
import 'constants.dart';

/// Recovery codes (forgotten password) and partner logins.
class AccountHelper {
  static String _err(Object e) => e.toString().replaceAll(RegExp(r'\w*Exception: '), '');

  /// Shows a recovery code once, with a copy button. Returns when the user confirms.
  static Future<void> showRecoveryCode(BuildContext context, String code, {bool isNew = true}) {
    return showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (ctx) => AlertDialog(
        title: Text('ریکوری کوڈ محفوظ کریں (Save your recovery code)',
            style: GoogleFonts.inter(fontWeight: FontWeight.bold, fontSize: 16)),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'اگر پاس ورڈ بھول جائیں تو اس کوڈ سے نیا پاس ورڈ بنا سکتے ہیں۔ اسے لکھ لیں یا تصویر لے لیں۔\n'
              'If you forget your password, this code lets you set a new one. Write it down or take a photo.',
              style: GoogleFonts.inter(fontSize: 13, height: 1.4),
            ),
            const SizedBox(height: 14),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(vertical: 14),
              decoration: BoxDecoration(
                color: AppConstants.softGreenChip,
                borderRadius: BorderRadius.circular(10),
                border: Border.all(color: AppConstants.deepEmerald.withValues(alpha: 0.3)),
              ),
              child: SelectableText(
                code,
                textAlign: TextAlign.center,
                style: GoogleFonts.robotoMono(fontSize: 22, fontWeight: FontWeight.bold, letterSpacing: 2,
                    color: AppConstants.deepEmerald),
              ),
            ),
            const SizedBox(height: 8),
            Text(
              isNew ? 'یہ کوڈ دوبارہ نہیں دکھایا جائے گا۔ (It will not be shown again.)'
                    : 'پرانا کوڈ اب کام نہیں کرے گا۔ (Your old code no longer works.)',
              style: GoogleFonts.inter(fontSize: 12, color: AppConstants.alertRed),
            ),
          ],
        ),
        actions: [
          TextButton.icon(
            onPressed: () {
              Clipboard.setData(ClipboardData(text: code));
              ScaffoldMessenger.of(ctx).showSnackBar(const SnackBar(content: Text('Copied')));
            },
            icon: const Icon(Icons.copy, size: 16),
            label: const Text('Copy'),
          ),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: AppConstants.deepEmerald),
            onPressed: () => Navigator.pop(ctx),
            child: const Text('میں نے محفوظ کر لیا (Saved)', style: TextStyle(color: Colors.white)),
          ),
        ],
      ),
    );
  }

  /// Menu: make a new recovery code (for owners who signed up before codes existed).
  static Future<void> createRecoveryCode(BuildContext context) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('نیا ریکوری کوڈ؟ (New recovery code?)'),
        content: const Text('A new code replaces your old one. Use it on the login screen if you forget your password.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Create')),
        ],
      ),
    );
    if (ok != true || !context.mounted) return;
    try {
      final res = await ApiClient().post('/auth/recovery-code', {});
      if (context.mounted) await showRecoveryCode(context, res['recovery_code'].toString(), isNew: false);
    } catch (e) {
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('⚠️ ${_err(e)}'), backgroundColor: AppConstants.alertRed));
      }
    }
  }

  /// Login screen: username + recovery code + new password.
  static Future<void> forgotPassword(BuildContext context, {String username = ''}) async {
    final user = TextEditingController(text: username);
    final code = TextEditingController();
    final pass = TextEditingController();
    String? error;
    bool busy = false;
    String? newCode;

    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(builder: (ctx, setD) {
        Future<void> submit() async {
          if (user.text.trim().isEmpty || code.text.trim().isEmpty || pass.text.length < 8) {
            setD(() => error = 'Fill all fields; the new password needs at least 8 characters.');
            return;
          }
          setD(() { busy = true; error = null; });
          try {
            final res = await ApiClient().post('/auth/reset-password', {
              'username': user.text.trim(), 'recovery_code': code.text.trim(), 'new_password': pass.text,
            });
            newCode = res['recovery_code']?.toString();
            if (ctx.mounted) Navigator.pop(ctx);
          } catch (e) {
            setD(() { busy = false; error = _err(e); });
          }
        }

        return AlertDialog(
          title: Text('پاس ورڈ بھول گئے؟ (Forgot password)', style: GoogleFonts.inter(fontWeight: FontWeight.bold, fontSize: 16)),
          content: SingleChildScrollView(
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Text('Enter the recovery code you saved when you signed up.',
                  style: GoogleFonts.inter(fontSize: 12, color: AppConstants.textMuted)),
              const SizedBox(height: 8),
              TextField(controller: user, decoration: const InputDecoration(labelText: 'Username')),
              TextField(controller: code, textCapitalization: TextCapitalization.characters,
                  decoration: const InputDecoration(labelText: 'Recovery code (XXXX-XXXX-XXXX)')),
              TextField(controller: pass, obscureText: true,
                  decoration: const InputDecoration(labelText: 'New password (min 8 characters)')),
              if (error != null) ...[
                const SizedBox(height: 10),
                Text(error!, style: GoogleFonts.inter(fontSize: 12, color: AppConstants.alertRed)),
              ],
            ]),
          ),
          actions: [
            TextButton(onPressed: busy ? null : () => Navigator.pop(ctx), child: const Text('Cancel')),
            ElevatedButton(
              style: ElevatedButton.styleFrom(backgroundColor: AppConstants.deepEmerald),
              onPressed: busy ? null : submit,
              child: Text(busy ? '...' : 'Reset password', style: const TextStyle(color: Colors.white)),
            ),
          ],
        );
      }),
    );

    if (newCode != null && context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
        content: Text('✅ پاس ورڈ تبدیل ہو گیا۔ نئے پاس ورڈ سے لاگ ان کریں۔ (Password reset. Sign in with the new password.)'),
        backgroundColor: AppConstants.deepEmerald,
      ));
      await showRecoveryCode(context, newCode!, isNew: true);
    }
  }

  /// Menu: partner logins with full owner access to this shop.
  static Future<void> showPartners(BuildContext context) async {
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.white,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(20))),
      builder: (ctx) => const _PartnersSheet(),
    );
  }
}

class _PartnersSheet extends StatefulWidget {
  const _PartnersSheet();
  @override
  State<_PartnersSheet> createState() => _PartnersSheetState();
}

class _PartnersSheetState extends State<_PartnersSheet> {
  List<dynamic> _partners = [];
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() { _loading = true; _error = null; });
    try {
      final data = await ApiClient().get('/auth/partners');
      setState(() { _partners = data is List ? data : []; _loading = false; });
    } catch (e) {
      setState(() { _error = AccountHelper._err(e); _loading = false; });
    }
  }

  Future<void> _add() async {
    final name = TextEditingController();
    final user = TextEditingController();
    final pass = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('نیا شراکت دار (Add partner)'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          Text('Partners get full owner access: sales, khata, reports and settings.',
              style: GoogleFonts.inter(fontSize: 12, color: AppConstants.textMuted)),
          TextField(controller: name, decoration: const InputDecoration(labelText: 'Name')),
          TextField(controller: user, decoration: const InputDecoration(labelText: 'Username')),
          TextField(controller: pass, obscureText: true, decoration: const InputDecoration(labelText: 'Password (min 8 characters)')),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Add')),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await ApiClient().post('/auth/partners', {'name': name.text.trim(), 'username': user.text.trim(), 'password': pass.text});
      await _load();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text('✅ ${name.text.trim()} can now sign in as "${user.text.trim()}"'),
          backgroundColor: AppConstants.deepEmerald,
        ));
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('⚠️ ${AccountHelper._err(e)}'), backgroundColor: AppConstants.alertRed));
      }
    }
  }

  Future<void> _remove(Map p) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Remove ${p['name']}?'),
        content: const Text('Their login stops working straight away. Shop data is not deleted.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: AppConstants.alertRed),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Remove', style: TextStyle(color: Colors.white)),
          ),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await ApiClient().delete('/auth/partners/${p['id']}');
      await _load();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('⚠️ ${AccountHelper._err(e)}'), backgroundColor: AppConstants.alertRed));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(20, 18, 20, 12),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(children: [
              Expanded(child: Text('شراکت دار (Partners)', style: GoogleFonts.inter(fontSize: 17, fontWeight: FontWeight.bold))),
              TextButton.icon(onPressed: _add, icon: const Icon(Icons.person_add_alt_1), label: const Text('Add')),
            ]),
            Text('Owner logins for this shop', style: GoogleFonts.inter(fontSize: 12, color: AppConstants.textMuted)),
            const SizedBox(height: 8),
            if (_loading)
              const Padding(padding: EdgeInsets.all(20), child: Center(child: CircularProgressIndicator()))
            else if (_error != null)
              Text(_error!, style: const TextStyle(color: AppConstants.alertRed))
            else
              ..._partners.map((p) {
                final active = p['is_active'] != false;
                final main = p['is_main_owner'] == true;
                return ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: CircleAvatar(
                    backgroundColor: AppConstants.softGreenChip,
                    child: Icon(main ? Icons.star : Icons.person, color: AppConstants.deepEmerald),
                  ),
                  title: Text('${p['name']}', style: TextStyle(decoration: active ? null : TextDecoration.lineThrough)),
                  subtitle: Text('${p['username']}${main ? ' • main owner' : ''}${active ? '' : ' • removed'}'),
                  trailing: (!main && active)
                      ? IconButton(icon: const Icon(Icons.person_remove_outlined, color: AppConstants.alertRed),
                          onPressed: () => _remove(p as Map))
                      : null,
                );
              }),
          ],
        ),
      ),
    );
  }
}
