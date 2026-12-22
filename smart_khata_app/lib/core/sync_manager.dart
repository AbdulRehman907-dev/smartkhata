import 'package:flutter/foundation.dart';
import 'dart:convert';
import 'package:shared_preferences/shared_preferences.dart';
import 'api_client.dart';
import 'database_helper.dart';
import 'constants.dart';
import '../models/product.dart';
import '../models/customer.dart';

/// What one send did: records the server took (new or already there) and records it refused.
class SyncResult {
  final int orders, attendance, other, failed;
  const SyncResult({this.orders = 0, this.attendance = 0, this.other = 0, this.failed = 0});
  int get sent => orders + attendance + other;
}

class SyncManager {
  final ApiClient _apiClient = ApiClient();
  final DatabaseHelper _dbHelper = DatabaseHelper.instance;

  /// Goes up whenever queued records were sent, so an open screen can show the new figures.
  static final ValueNotifier<int> sentCount = ValueNotifier(0);

  /// The send now running: "Sync Now" and automatic sending share it instead of sending the same records twice.
  static Future<SyncResult>? _running;

  static const Map<String, String> _tableFor = {
    'khata_payment': 'pending_khata',
    'return': 'pending_returns',
    'expense': 'pending_expenses',
  };

  /// Sends the records waiting on this phone. Throws when the server cannot be reached; everything then stays queued.
  Future<SyncResult> pushPending() => _running ??= _push().whenComplete(() => _running = null);

  // Each record is applied by the server through the normal rules; it leaves the queue only when the server
  // confirms it (success or duplicate). Rejected records are kept as failed with a reason.
  Future<SyncResult> _push() async {
    final pendingOrders = await _dbHelper.getPendingOrders();
    final pendingAtt = await _dbHelper.getPendingAttendance();
    final queued = <String, List<Map<String, dynamic>>>{};
    for (final t in DatabaseHelper.queueTables) {
      queued[t] = await _dbHelper.getQueued(t);
    }
    if (pendingOrders.isEmpty && pendingAtt.isEmpty && queued.values.every((l) => l.isEmpty)) {
      return const SyncResult();
    }

    List<Map<String, dynamic>> decode(List<Map<String, dynamic>> rows) =>
        rows.take(100).map((r) => Map<String, dynamic>.from(jsonDecode(r['payload_json']))).toList();

    final pushRes = await _apiClient.post('/sync/push', {
      'orders': decode(pendingOrders),
      'attendance': [
        for (final a in pendingAtt) {'employee_id': a['employee_id'], 'date': a['date'], 'status': a['status']}
      ],
      'khata_payments': decode(queued['pending_khata']!),
      'returns': decode(queued['pending_returns']!),
      'expenses': decode(queued['pending_expenses']!),
    });
    if (pushRes is! Map || pushRes['results'] is! List) {
      throw const FormatException('The server did not confirm the records.');
    }

    int orders = 0, attendance = 0, other = 0, failed = 0;
    for (final r in pushRes['results'] as List) {
      if (r is! Map) continue;
      final type = r['entity_type'];
      final cid = r['client_id']?.toString();
      final ok = r['status'] == 'success' || r['status'] == 'duplicate';
      if (type == 'attendance') {
        ok ? attendance++ : failed++;
        continue;
      }
      final table = type == 'order' ? 'pending_orders' : _tableFor[type];
      if (table == null || cid == null) continue;
      if (ok) {
        await _dbHelper.removeQueued(table, cid);
        type == 'order' ? orders++ : other++;
      } else {
        await _dbHelper.markQueuedFailed(table, cid, (r['message'] ?? 'Rejected by server').toString());
        failed++;
      }
    }
    // Only the attendance that was sent: a mark made meanwhile stays for the next send.
    await _dbHelper.removePendingAttendance([for (final a in pendingAtt) a['id'] as int]);
    sentCount.value++;
    return SyncResult(orders: orders, attendance: attendance, other: other, failed: failed);
  }

  /// Fetches products and customers changed since the last time (server wins).
  Future<void> pullCatalogue() async {
    final prefs = await SharedPreferences.getInstance();
    final lastSync = prefs.getString(AppConstants.lastSyncKey);
    final pullData = await _apiClient
        .get(lastSync == null || lastSync.isEmpty ? '/sync/pull' : '/sync/pull?since_timestamp=$lastSync');
    if (pullData is! Map) return;
    // A sale saved offline meanwhile already lowered the stock kept here: keep that until the sale is sent.
    if ((await _dbHelper.getPendingOrders()).isNotEmpty) return;

    if (pullData['products'] != null) {
      await _dbHelper.saveProducts([for (final p in pullData['products'] as List) Product.fromJson(p)]);
    }
    if (pullData['customers'] != null) {
      await _dbHelper.saveCustomers([for (final c in pullData['customers'] as List) Customer.fromJson(c)]);
    }
    if (pullData['server_timestamp'] != null) {
      await prefs.setString(AppConstants.lastSyncKey, pullData['server_timestamp']);
    }
  }

  /// "Sync Now": send, then fetch.
  Future<Map<String, dynamic>> performSync() async {
    final r = await pushPending();
    await pullCatalogue();
    return {
      'status': 'success',
      'pushed_orders': r.orders,
      'pushed_attendance': r.attendance,
      'pushed_other': r.other,
      'failed': r.failed,
      'last_sync': DateTime.now().toIso8601String(),
    };
  }
}
