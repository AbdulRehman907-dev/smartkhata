import 'dart:async';
import 'dart:convert';
import 'package:shared_preferences/shared_preferences.dart';
import 'api_client.dart';
import 'database_helper.dart';
import 'constants.dart';
import '../models/product.dart';
import '../models/customer.dart';

class SyncManager {
  final ApiClient _apiClient = ApiClient();
  final DatabaseHelper _dbHelper = DatabaseHelper.instance;

  // Retry with increasing delay after a failed push: 30 s doubling up to 15 min (SRS UC-10).
  static Timer? _retryTimer;
  static int _retrySeconds = 30;

  static void _scheduleRetry() {
    _retryTimer?.cancel();
    final delay = Duration(seconds: _retrySeconds);
    _retrySeconds = (_retrySeconds * 2).clamp(30, 900);
    _retryTimer = Timer(delay, () async {
      try {
        await SyncManager().performSync();
      } catch (_) {}
    });
  }

  static const Map<String, String> _tableFor = {
    'khata_payment': 'pending_khata',
    'return': 'pending_returns',
    'expense': 'pending_expenses',
  };

  Future<Map<String, dynamic>> performSync() async {
    int pushedOrders = 0;
    int pushedAttendance = 0;
    int pushedOther = 0;
    int failed = 0;

    // 1. PUSH pending writes. Each record is applied by the server through the
    // normal rules; it leaves the queue only when the server confirms it
    // (success or duplicate). Rejected records are kept as failed with a reason.
    final pendingOrders = await _dbHelper.getPendingOrders();
    final pendingAtt = await _dbHelper.getPendingAttendance();
    final queued = <String, List<Map<String, dynamic>>>{};
    for (final t in DatabaseHelper.queueTables) {
      queued[t] = await _dbHelper.getQueued(t);
    }
    final hasWork = pendingOrders.isNotEmpty || pendingAtt.isNotEmpty || queued.values.any((l) => l.isNotEmpty);

    if (hasWork) {
      List<Map<String, dynamic>> decode(List<Map<String, dynamic>> rows) =>
          rows.take(100).map((r) => Map<String, dynamic>.from(jsonDecode(r['payload_json']))).toList();

      final attList = pendingAtt.map((a) => {
            'employee_id': a['employee_id'],
            'date': a['date'],
            'status': a['status'],
          }).toList();

      try {
        final pushRes = await _apiClient.post('/sync/push', {
          'orders': decode(pendingOrders),
          'attendance': attList,
          'khata_payments': decode(queued['pending_khata']!),
          'returns': decode(queued['pending_returns']!),
          'expenses': decode(queued['pending_expenses']!),
        });

        if (pushRes is Map && pushRes['results'] is List) {
          for (final r in pushRes['results'] as List) {
            if (r is! Map) continue;
            final type = r['entity_type'];
            final cid = r['client_id']?.toString();
            final ok = r['status'] == 'success' || r['status'] == 'duplicate';
            if (type == 'attendance') continue;
            final table = type == 'order' ? 'pending_orders' : _tableFor[type];
            if (table == null || cid == null) continue;
            if (ok) {
              await _dbHelper.removeQueued(table, cid);
              if (type == 'order') {
                pushedOrders++;
              } else {
                pushedOther++;
              }
            } else {
              await _dbHelper.markQueuedFailed(table, cid, (r['message'] ?? 'Rejected by server').toString());
              failed++;
            }
          }
        }

        await _dbHelper.clearPendingAttendance();
        pushedAttendance += pendingAtt.length;
        _retrySeconds = 30;
        _retryTimer?.cancel();
      } catch (e) {
        // Network or server failure: keep everything queued and retry later
        _scheduleRetry();
      }
    }

    // 2. PULL Catalogue Updates (Server Wins)
    final prefs = await SharedPreferences.getInstance();
    final lastSync = prefs.getString(AppConstants.lastSyncKey);

    String pullPath = '/sync/pull';
    if (lastSync != null && lastSync.isNotEmpty) {
      pullPath += '?since_timestamp=$lastSync';
    }

    final pullData = await _apiClient.get(pullPath);
    if (pullData is Map) {
      if (pullData['products'] != null) {
        List<Product> prods = (pullData['products'] as List)
            .map((p) => Product.fromJson(p))
            .toList();
        await _dbHelper.saveProducts(prods);
      }

      if (pullData['customers'] != null) {
        List<Customer> custs = (pullData['customers'] as List)
            .map((c) => Customer.fromJson(c))
            .toList();
        await _dbHelper.saveCustomers(custs);
      }

      if (pullData['server_timestamp'] != null) {
        await prefs.setString(AppConstants.lastSyncKey, pullData['server_timestamp']);
      }
    }

    return {
      'status': 'success',
      'pushed_orders': pushedOrders,
      'pushed_attendance': pushedAttendance,
      'pushed_other': pushedOther,
      'failed': failed,
      'last_sync': DateTime.now().toIso8601String(),
    };
  }
}
