import 'package:flutter_test/flutter_test.dart';
import 'package:smart_khata_app/core/stock_rules.dart';
import 'package:smart_khata_app/models/product.dart';

Product _p(String name, double stock, {double threshold = 5, String unit = 'piece'}) => Product(
      id: name,
      name: name,
      category: 'General',
      unit: unit,
      buyingPrice: 10,
      sellingPrice: 12,
      currentStock: stock,
      lowStockThreshold: threshold,
      updatedAt: '',
    );

void main() {
  group('Cart quantity never goes past the stock', () {
    test('one more fits only while it is in stock', () {
      expect(canAddOne(0, 25), isTrue);
      expect(canAddOne(24, 25), isTrue);
      expect(canAddOne(25, 25), isFalse); // the 26th Desi Ghee
      expect(canAddOne(0, 0), isFalse); // out of stock
      expect(canAddOne(1, 1.5), isFalse); // 2 kg asked, 1.5 kg left
    });

    test('a quantity above the stock says how much is left', () {
      final ghee = _p('Desi Ghee', 25);
      expect(stockShortfall(ghee, 25), isNull);
      expect(stockShortfall(ghee, 38), 'Only 25 piece of Desi Ghee in stock');
      expect(stockShortfall(_p('Rice', 2.5, unit: 'kg'), 3), 'Only 2.5 kg of Rice in stock');
      expect(stockShortfall(_p('Eggs', 0), 1), 'Eggs is out of stock');
    });
  });

  group('Inventory filters and counts', () {
    final products = [_p('A', 50), _p('B', 4), _p('C', 0), _p('D', 5), _p('E', -1)];

    test('low stock is at or under the threshold, as on the dashboard and the server', () {
      expect(products.where(isLowStock).map((p) => p.name), ['B', 'C', 'D', 'E']);
      expect(products.where(isOutOfStock).map((p) => p.name), ['C', 'E']);
    });

    test('each chip shows its own products; "all" shows every one', () {
      expect(applyStockFilter(products, 0).length, 5);
      expect(applyStockFilter(products, 1).length, 4);
      expect(applyStockFilter(products, 2).length, 2);
    });
  });
}
