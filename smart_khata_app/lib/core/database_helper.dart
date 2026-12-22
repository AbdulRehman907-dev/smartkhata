import 'package:flutter/foundation.dart';
import 'package:sqflite/sqflite.dart';
import 'package:path/path.dart';
import 'shop_id.dart';
import '../models/product.dart';
import '../models/customer.dart';

class DatabaseHelper {
  static final DatabaseHelper instance = DatabaseHelper._init();
  static Database? _database;

  DatabaseHelper._init();

  Future<Database?> get database async {
    if (kIsWeb) return null; // Safe fallback for Chrome/Edge web environment
    if (_database != null) return _database!;
    try {
      _database = await _initDB('smart_khata_local.db');
      return _database;
    } catch (e) {
      return null;
    }
  }

  Future<Database> _initDB(String filePath) async {
    final dbPath = await getDatabasesPath();
    final path = join(dbPath, filePath);

    return await openDatabase(path, version: 3, onCreate: _createDB, onUpgrade: _upgradeDB);
  }

  Future<void> _createDB(Database db, int version) async {
    // Catalogue Tables
    await db.execute('''
      CREATE TABLE products (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        urdu_name TEXT,
        category TEXT,
        unit TEXT,
        buying_price REAL,
        selling_price REAL,
        current_stock REAL,
        low_stock_threshold REAL,
        supplier_id TEXT,
        updated_at TEXT
      )
    ''');

    await db.execute('''
      CREATE TABLE suppliers (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        phone TEXT,
        address TEXT,
        notes TEXT,
        total_purchased REAL,
        total_paid REAL,
        balance_owed REAL,
        updated_at TEXT
      )
    ''');

    await db.execute('''
      CREATE TABLE customers (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        phone TEXT,
        address TEXT,
        type TEXT,
        balance_due REAL,
        updated_at TEXT
      )
    ''');

    await db.execute('''
      CREATE TABLE employees (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        role_title TEXT,
        salary_type TEXT,
        salary_rate REAL,
        phone TEXT,
        active INTEGER,
        user_account_id TEXT,
        updated_at TEXT
      )
    ''');

    // Pending Write Queues
    await db.execute('''
      CREATE TABLE pending_orders (
        client_id TEXT PRIMARY KEY,
        payload_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        error TEXT,
        shop TEXT
      )
    ''');
    await _createQueueTables(db);

    await db.execute('''
      CREATE TABLE pending_attendance (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        employee_id TEXT NOT NULL,
        date TEXT NOT NULL,
        status TEXT NOT NULL,
        shop TEXT
      )
    ''');
  }

  /// Offline queues for khata payments, returns, and expenses (SRS FR-13).
  /// Each row keeps its client_id until the server confirms it; a row the server
  /// rejects is kept as 'failed' with the reason for the owner to retry or discard.
  static const queueTables = ['pending_khata', 'pending_returns', 'pending_expenses'];

  Future<void> _createQueueTables(Database db) async {
    for (final t in queueTables) {
      await db.execute('''
        CREATE TABLE IF NOT EXISTS $t (
          client_id TEXT PRIMARY KEY,
          payload_json TEXT NOT NULL,
          created_at TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'pending',
          error TEXT,
          shop TEXT
        )
      ''');
    }
  }

  Future<void> _upgradeDB(Database db, int oldVersion, int newVersion) async {
    if (oldVersion < 2) {
      await db.execute("ALTER TABLE pending_orders ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'");
      await db.execute('ALTER TABLE pending_orders ADD COLUMN error TEXT');
      await _createQueueTables(db);
    }
    if (oldVersion < 3) {
      // Records now carry their shop. The ones already waiting belong to the shop that is logged in.
      final shop = await currentShopId();
      for (final t in ['pending_orders', 'pending_attendance', ...queueTables]) {
        final columns = await db.rawQuery('PRAGMA table_info($t)');
        if (!columns.any((c) => c['name'] == 'shop')) await db.execute('ALTER TABLE $t ADD COLUMN shop TEXT');
        if (shop != null) await db.update(t, {'shop': shop});
      }
    }
  }

  /// Rows of the shop that is logged in. A phone can be used by two shops in turn, and one shop's sales must never be
  /// sent to the other: they wait until their own shop logs in again. (No shop: saved before shops were recorded.)
  Future<List<Map<String, dynamic>>> _mine(String table, [String? status]) async {
    final db = await instance.database;
    if (db == null) return [];
    return db.query(table,
        where: '(shop = ? OR shop IS NULL)${status == null ? '' : ' AND status = ?'}',
        whereArgs: [await currentShopId() ?? '', if (status != null) status]);
  }

  /// Whether this shop has anything waiting to be sent.
  Future<bool> hasPendingRecords() async {
    for (final t in ['pending_orders', ...queueTables]) {
      if ((await _mine(t, 'pending')).isNotEmpty) return true;
    }
    return (await _mine('pending_attendance')).isNotEmpty;
  }

  Future<void> queueRecord(String table, String clientId, String jsonPayload) async {
    final db = await instance.database;
    if (db == null) return;
    await db.insert(table, {
      'client_id': clientId,
      'payload_json': jsonPayload,
      'created_at': DateTime.now().toIso8601String(),
      'status': 'pending',
      'shop': await currentShopId(),
    }, conflictAlgorithm: ConflictAlgorithm.replace);
  }

  Future<List<Map<String, dynamic>>> getQueued(String table, {String status = 'pending'}) => _mine(table, status);

  Future<void> removeQueued(String table, String clientId) async {
    final db = await instance.database;
    if (db == null) return;
    await db.delete(table, where: 'client_id = ?', whereArgs: [clientId]);
  }

  Future<void> markQueuedFailed(String table, String clientId, String error) async {
    final db = await instance.database;
    if (db == null) return;
    await db.update(table, {'status': 'failed', 'error': error}, where: 'client_id = ?', whereArgs: [clientId]);
  }

  Future<void> retryQueued(String table, String clientId) async {
    final db = await instance.database;
    if (db == null) return;
    await db.update(table, {'status': 'pending', 'error': null}, where: 'client_id = ?', whereArgs: [clientId]);
  }

  /// All failed records across queues, for the Sync screen.
  Future<List<Map<String, dynamic>>> getFailedRecords() async {
    final out = <Map<String, dynamic>>[];
    for (final t in ['pending_orders', ...queueTables]) {
      final rows = await _mine(t, 'failed');
      out.addAll(rows.map((r) => {...r, 'table': t}));
    }
    return out;
  }

  // Save/Overwrite Catalogue Data (Server Wins)
  Future<void> saveProducts(List<Product> products) async {
    final db = await instance.database;
    if (db == null) return;
    final batch = db.batch();
    for (var p in products) {
      batch.insert('products', p.toJson(), conflictAlgorithm: ConflictAlgorithm.replace);
    }
    await batch.commit(noResult: true);
  }

  Future<List<Product>> getCachedProducts() async {
    final db = await instance.database;
    if (db == null) return [];
    final maps = await db.query('products');
    return maps.map((m) => Product.fromJson(m)).toList();
  }

  Future<void> saveCustomers(List<Customer> customers) async {
    final db = await instance.database;
    if (db == null) return;
    final batch = db.batch();
    for (var c in customers) {
      batch.insert('customers', c.toJson(), conflictAlgorithm: ConflictAlgorithm.replace);
    }
    await batch.commit(noResult: true);
  }

  Future<List<Customer>> getCachedCustomers() async {
    final db = await instance.database;
    if (db == null) return [];
    final maps = await db.query('customers');
    return maps.map((m) => Customer.fromJson(m)).toList();
  }

  // Pending Queue Methods
  Future<void> queueOfflineOrder(String clientId, String jsonPayload) async {
    final db = await instance.database;
    if (db == null) return;
    await db.insert('pending_orders', {
      'client_id': clientId,
      'payload_json': jsonPayload,
      'created_at': DateTime.now().toIso8601String(),
      'shop': await currentShopId(),
    }, conflictAlgorithm: ConflictAlgorithm.replace);
  }

  /// A sale queued offline lowers the stock and raises the khata kept on the phone at once (SRS Table 4.17:
  /// provisional until sync), so the next sale cannot sell what is already gone. The server's figures replace
  /// these at the next sync.
  Future<void> applyOfflineSale(Map<String, dynamic> order) async {
    final db = await instance.database;
    if (db == null) return;
    await db.transaction((txn) async {
      for (final raw in (order['line_items'] as List? ?? const [])) {
        final line = Map<String, dynamic>.from(raw as Map);
        await txn.rawUpdate('UPDATE products SET current_stock = MAX(0, current_stock - ?) WHERE id = ?',
            [(line['quantity'] as num?)?.toDouble() ?? 0.0, line['product_id']]);
      }
      final customerId = order['customer_id'];
      final onKhata = (order['amount_added_to_khata'] as num?)?.toDouble() ?? 0.0;
      if (customerId != null && onKhata > 0) {
        await txn.rawUpdate('UPDATE customers SET balance_due = balance_due + ? WHERE id = ?', [onKhata, customerId]);
      }
    });
  }

  Future<List<Map<String, dynamic>>> getPendingOrders() => _mine('pending_orders', 'pending');

  Future<void> removePendingOrder(String clientId) async {
    final db = await instance.database;
    if (db == null) return;
    await db.delete('pending_orders', where: 'client_id = ?', whereArgs: [clientId]);
  }

  Future<void> queueOfflineAttendance(String employeeId, String date, String status) async {
    final db = await instance.database;
    if (db == null) return;
    await db.insert('pending_attendance', {
      'employee_id': employeeId,
      'date': date,
      'status': status,
      'shop': await currentShopId(),
    });
  }

  Future<List<Map<String, dynamic>>> getPendingAttendance() => _mine('pending_attendance');

  Future<void> removePendingAttendance(List<int> ids) async {
    final db = await instance.database;
    if (db == null || ids.isEmpty) return;
    await db.delete('pending_attendance', where: 'id IN (${List.filled(ids.length, '?').join(',')})', whereArgs: ids);
  }
}
