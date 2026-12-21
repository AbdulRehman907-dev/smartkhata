/// Other names a shop uses for a product in voice commands ("chol, kainat, ٹوٹا چاول"), typed on Add / Edit Product
/// and learnt when the owner picks what a spoken word meant (22 Dec 2026).
library;

/// "chol, kainat ، ٹوٹا چاول" -> ["chol", "kainat", "ٹوٹا چاول"]: split at commas (English or Urdu) or new lines,
/// trimmed, no repeats (case ignored), at most 40 letters each and 30 names.
List<String> parseOtherNames(String typed) {
  final out = <String>[];
  final seen = <String>{};
  for (final raw in typed.split(RegExp(r'[,،;\n]'))) {
    var n = raw.trim().replaceAll(RegExp(r'\s+'), ' ');
    if (n.length > 40) n = n.substring(0, 40);
    if (n.isEmpty || !seen.add(n.toLowerCase())) continue;
    out.add(n);
    if (out.length == 30) break;
  }
  return out;
}

String formatOtherNames(List<String> names) => names.join(', ');
