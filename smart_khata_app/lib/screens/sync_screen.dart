import 'dart:convert';
import 'dart:io';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';
import '../core/constants.dart';
import '../core/database_helper.dart';
import '../core/sync_manager.dart';
import '../core/api_client.dart';

class SyncScreen extends StatefulWidget {
  const SyncScreen({super.key});

  @override
  State<SyncScreen> createState() => _SyncScreenState();
}

class _SyncScreenState extends State<SyncScreen> {
  int _pendingOrdersCount = 0;
  int _pendingAttendanceCount = 0;
  int _pendingOtherCount = 0;
  List<Map<String, dynamic>> _failed = [];
  bool _isSyncing = false;
  String? _syncMessage;

  @override
  void initState() {
    super.initState();
    _loadPendingCounts();
    SyncManager.sentCount.addListener(_loadPendingCounts);
  }

  @override
  void dispose() {
    SyncManager.sentCount.removeListener(_loadPendingCounts);
    super.dispose();
  }

  Future<void> _loadPendingCounts() async {
    final orders = await DatabaseHelper.instance.getPendingOrders();
    final att = await DatabaseHelper.instance.getPendingAttendance();
    int other = 0;
    for (final t in DatabaseHelper.queueTables) {
      other += (await DatabaseHelper.instance.getQueued(t)).length;
    }
    final failed = await DatabaseHelper.instance.getFailedRecords();
    if (!mounted) return;
    setState(() {
      _pendingOrdersCount = orders.length;
      _pendingAttendanceCount = att.length;
      _pendingOtherCount = other;
      _failed = failed;
    });
  }

  Future<void> _triggerManualSync() async {
    setState(() {
      _isSyncing = true;
      _syncMessage = null;
    });

    try {
      final syncManager = SyncManager();
      final res = await syncManager.performSync();
      if (!mounted) return;
      setState(() {
        _syncMessage = 'Sync complete: ${res['pushed_orders']} orders, ${res['pushed_attendance']} attendance, '
            '${res['pushed_other'] ?? 0} payments/returns/expenses sent'
            '${(res['failed'] ?? 0) > 0 ? ' • ${res['failed']} rejected (see below)' : ''}.';
        _isSyncing = false;
      });
      _loadPendingCounts();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _syncMessage = 'Sync Error: ${e.toString()}';
        _isSyncing = false;
      });
    }
  }

  Future<void> _exportBackupFile() async {
    setState(() {
      _isSyncing = true;
      _syncMessage = null;
    });
    try {
      final client = ApiClient();
      final backupData = await client.get('/backup/export');
      final jsonStr = const JsonEncoder.withIndent('  ').convert(backupData);

      final dateStr = DateTime.now().toIso8601String().split('T').first;
      final fileName = 'smart_khata_backup_$dateStr.json';

      if (!kIsWeb) {
        final tempDir = await getTemporaryDirectory();
        final file = File('${tempDir.path}/$fileName');
        await file.writeAsString(jsonStr, flush: true);
        // Keep a copy in the app's own storage so it can be restored later (FR-12)
        final keepDir = Directory('${(await getApplicationDocumentsDirectory()).path}/backups');
        await keepDir.create(recursive: true);
        final stamp = DateTime.now().toIso8601String().replaceAll(':', '-').split('.').first;
        await File('${keepDir.path}/smart_khata_backup_$stamp.json').writeAsString(jsonStr, flush: true);

        final xfile = XFile(file.path, mimeType: 'application/json', name: fileName);
        await Share.shareXFiles(
          [xfile],
          subject: 'Smart Khata JSON Database Backup ($dateStr)',
          text: 'Smart Khata complete store database backup for USB / Drive / WhatsApp storage.',
        );

        if (!mounted) return;
        setState(() {
          _syncMessage = 'Backup Exported & Shared! ($fileName - ${jsonStr.length} bytes)';
          _isSyncing = false;
        });
      } else {
        if (!mounted) return;
        setState(() {
          _syncMessage = 'Backup Export Ready! ($fileName - ${jsonStr.length} bytes)';
          _isSyncing = false;
        });
      }
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _syncMessage = 'Export Error: ${e.toString()}';
        _isSyncing = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppConstants.creamBg,
      appBar: AppBar(
        title: Text('Offline Sync & Backup', style: GoogleFonts.instrumentSerif(color: AppConstants.charcoal, fontSize: 24, fontWeight: FontWeight.bold)),
        backgroundColor: AppConstants.creamBg,
        elevation: 0,
        iconTheme: const IconThemeData(color: AppConstants.charcoal),
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(16.0),
        child: Column(
          children: [
            Container(
              padding: const EdgeInsets.all(20),
              decoration: BoxDecoration(
                color: AppConstants.surfaceWhite,
                borderRadius: BorderRadius.circular(20),
                border: Border.all(color: AppConstants.softBorder),
                boxShadow: [
                  BoxShadow(
                    color: Colors.black.withValues(alpha: 0.02),
                    blurRadius: 10,
                    offset: const Offset(0, 4),
                  ),
                ],
              ),
              child: Column(
                children: [
                  const CircleAvatar(
                    radius: 30,
                    backgroundColor: AppConstants.softGreenChip,
                    child: Icon(Icons.cloud_sync, size: 32, color: AppConstants.deepEmerald),
                  ),
                  const SizedBox(height: 12),
                  Text('Pending Offline Sync Queue', style: GoogleFonts.instrumentSerif(color: AppConstants.charcoal, fontSize: 22, fontWeight: FontWeight.bold)),
                  const SizedBox(height: 16),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceAround,
                    children: [
                      _buildQueueTile('Queued Orders', '$_pendingOrdersCount'),
                      Container(height: 40, width: 1, color: AppConstants.softBorder),
                      _buildQueueTile('Queued Attendance', '$_pendingAttendanceCount'),
                      Container(height: 40, width: 1, color: AppConstants.softBorder),
                      _buildQueueTile('Payments & Expenses', '$_pendingOtherCount'),
                    ],
                  ),
                ],
              ),
            ),
            const SizedBox(height: 20),

            if (_syncMessage != null)
              Container(
                padding: const EdgeInsets.all(14),
                margin: const EdgeInsets.only(bottom: 16),
                decoration: BoxDecoration(
                  color: AppConstants.softGreenChip,
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: AppConstants.deepEmerald.withValues(alpha: 0.3)),
                ),
                child: Text(_syncMessage!, style: const TextStyle(color: AppConstants.deepEmerald, fontWeight: FontWeight.bold, fontSize: 13)),
              ),

            SizedBox(
              width: double.infinity,
              height: 52,
              child: ElevatedButton.icon(
                onPressed: _isSyncing ? null : _triggerManualSync,
                icon: const Icon(Icons.sync, color: Colors.white, size: 20),
                label: const Text('SYNC NOW WITH SERVER', style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold, fontSize: 15, letterSpacing: 0.5)),
                style: ElevatedButton.styleFrom(
                  backgroundColor: AppConstants.deepEmerald,
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                  elevation: 0,
                ),
              ),
            ),
            const SizedBox(height: 12),

            SizedBox(
              width: double.infinity,
              height: 52,
              child: OutlinedButton.icon(
                onPressed: _isSyncing ? null : _exportBackupFile,
                icon: const Icon(Icons.share_rounded, color: AppConstants.mutedTerracotta, size: 20),
                label: const Text('EXPORT & SHARE BACKUP (USB/DRIVE)', style: TextStyle(color: AppConstants.mutedTerracotta, fontWeight: FontWeight.bold, fontSize: 14)),
                style: OutlinedButton.styleFrom(
                  side: const BorderSide(color: AppConstants.mutedTerracotta, width: 1.5),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                ),
              ),
            ),
            const SizedBox(height: 12),
            SizedBox(
              width: double.infinity,
              height: 52,
              child: OutlinedButton.icon(
                onPressed: _isSyncing ? null : _restoreBackup,
                icon: const Icon(Icons.restore, color: AppConstants.deepEmerald, size: 20),
                label: const Text('RESTORE FROM BACKUP', style: TextStyle(color: AppConstants.deepEmerald, fontWeight: FontWeight.bold, fontSize: 14)),
                style: OutlinedButton.styleFrom(
                  side: const BorderSide(color: AppConstants.deepEmerald, width: 1.5),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                ),
              ),
            ),
            if (_failed.isNotEmpty) ...[
              const SizedBox(height: 24),
              Align(
                alignment: Alignment.centerLeft,
                child: Text('Rejected by server (${_failed.length})',
                    style: GoogleFonts.inter(fontWeight: FontWeight.bold, color: AppConstants.alertRed)),
              ),
              const SizedBox(height: 8),
              for (final f in _failed) _buildFailedTile(f),
            ],
          ],
        ),
      ),
    );
  }

  static const _tableLabels = {
    'pending_orders': 'Order',
    'pending_khata': 'Khata payment',
    'pending_returns': 'Return',
    'pending_expenses': 'Expense',
  };

  Widget _buildFailedTile(Map<String, dynamic> f) {
    final table = f['table'] as String;
    final cid = f['client_id'].toString();
    return Card(
      color: AppConstants.surfaceWhite,
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: const BorderSide(color: AppConstants.softBorder),
      ),
      child: ListTile(
        title: Text('${_tableLabels[table] ?? table} • ${f['created_at'].toString().substring(0, 16).replaceFirst('T', ' ')}',
            style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 13)),
        subtitle: Text(f['error']?.toString() ?? '', style: const TextStyle(color: AppConstants.alertRed, fontSize: 12)),
        trailing: Wrap(
          spacing: 4,
          children: [
            TextButton(
              onPressed: () async {
                await DatabaseHelper.instance.retryQueued(table, cid);
                await _loadPendingCounts();
              },
              child: const Text('RETRY'),
            ),
            TextButton(
              onPressed: () async {
                await DatabaseHelper.instance.removeQueued(table, cid);
                await _loadPendingCounts();
              },
              child: const Text('DISCARD', style: TextStyle(color: AppConstants.alertRed)),
            ),
          ],
        ),
      ),
    );
  }

  /// Restore (SRS UC-09, FR-12): shows what the backup contains and asks
  /// before importing. The server checks the shop, version and checksum.
  Future<void> _restoreBackup() async {
    String? jsonStr;
    final saved = <File>[];
    if (!kIsWeb) {
      final dir = Directory('${(await getApplicationDocumentsDirectory()).path}/backups');
      if (await dir.exists()) {
        saved.addAll(dir.listSync().whereType<File>().where((f) => f.path.endsWith('.json')));
        saved.sort((a, b) => b.path.compareTo(a.path));
      }
    }
    if (!mounted) return;
    final pasteCtrl = TextEditingController();
    final choice = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Restore from backup'),
        content: SizedBox(
          width: 420,
          child: SingleChildScrollView(
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (saved.isNotEmpty) const Text('Backups saved on this phone:', style: TextStyle(fontWeight: FontWeight.bold)),
              for (final f in saved.take(10))
                ListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.description),
                  title: Text(f.path.split(Platform.pathSeparator).last),
                  onTap: () => Navigator.pop(ctx, 'file:${f.path}'),
                ),
              const SizedBox(height: 8),
              const Text('Or paste the backup file contents:'),
              TextField(controller: pasteCtrl, maxLines: 4, decoration: const InputDecoration(hintText: '{ "version": ... }')),
            ]),
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('CANCEL')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, 'paste'), child: const Text('USE PASTED')),
        ],
      ),
    );
    if (choice == null) return;
    try {
      jsonStr = choice.startsWith('file:') ? await File(choice.substring(5)).readAsString() : pasteCtrl.text.trim();
      final data = Map<String, dynamic>.from(jsonDecode(jsonStr) as Map);
      final counts = <String, int>{
        for (final e in data.entries)
          if (e.value is List) e.key: (e.value as List).length,
      };
      if (!mounted) return;
      final ok = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Restore this backup?'),
          content: Text([
            'Exported: ${data['exported_at'] ?? '?'}',
            '',
            ...counts.entries.where((e) => e.value > 0).map((e) => '${e.key}: ${e.value}'),
            '',
            'Records are merged by id; newer records are not deleted.',
          ].join('\n')),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('CANCEL')),
            ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('RESTORE')),
          ],
        ),
      );
      if (ok != true) return;
      setState(() => _isSyncing = true);
      final res = await ApiClient().post('/backup/import', data);
      if (!mounted) return;
      final restored = Map<String, dynamic>.from((res as Map)['counts'] as Map);
      setState(() {
        _syncMessage = 'Backup restored: ${restored.values.fold<int>(0, (a, v) => a + (v as int))} records.';
        _isSyncing = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _syncMessage = 'Restore failed: ${e.toString().replaceAll(RegExp(r'\w*Exception: '), '')}';
        _isSyncing = false;
      });
    }
  }

  Widget _buildQueueTile(String title, String count) {
    return Column(
      children: [
        Text(count, style: GoogleFonts.instrumentSerif(color: AppConstants.mutedTerracotta, fontSize: 32, fontWeight: FontWeight.bold)),
        Text(title, style: const TextStyle(color: AppConstants.textMuted, fontSize: 13, fontWeight: FontWeight.w500)),
      ],
    );
  }
}
