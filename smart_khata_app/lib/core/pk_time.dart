/// The shop's day for a time the server saved.
///
/// The server saves times in UTC and counts report days in Pakistan time (UTC+5, no daylight saving). An entry made
/// at 01:30 on 8 Dec in Pakistan is saved as 20:30 on 7 Dec UTC, and belongs to 8 Dec.
String pakistanDate(Object? saved) {
  final text = (saved ?? '').toString();
  var time = DateTime.tryParse(text);
  if (time == null) return text;
  if (!time.isUtc) {
    // No offset written: the server's times are UTC
    time = DateTime.utc(time.year, time.month, time.day, time.hour, time.minute, time.second, time.millisecond,
        time.microsecond);
  }
  final pk = time.add(const Duration(hours: 5));
  String two(int n) => n.toString().padLeft(2, '0');
  return '${pk.year}-${two(pk.month)}-${two(pk.day)}';
}
