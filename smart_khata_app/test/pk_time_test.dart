import 'package:flutter_test/flutter_test.dart';
import 'package:smart_khata_app/core/pk_time.dart';

void main() {
  test('pakistanDate gives the shop day of a saved time', () {
    expect(pakistanDate('2026-12-07T20:30:00+00:00'), '2026-12-08'); // 01:30 on 8 Dec in Pakistan
    expect(pakistanDate('2026-12-07T18:59:59+00:00'), '2026-12-07'); // 23:59:59 on 7 Dec
    expect(pakistanDate('2026-12-07T19:00:00Z'), '2026-12-08'); // midnight in Pakistan
    expect(pakistanDate('2026-12-07T20:30:00.123456'), '2026-12-08'); // no offset written: the server's times are UTC
    expect(pakistanDate('2026-12-31T21:00:00+00:00'), '2027-01-01');
    expect(pakistanDate('2026-12-07'), '2026-12-07'); // a date alone stays that date
    expect(pakistanDate('not a date'), 'not a date');
    expect(pakistanDate(null), '');
  });
}
