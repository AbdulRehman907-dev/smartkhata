import 'dart:convert';
import 'package:shared_preferences/shared_preferences.dart';
import 'constants.dart';

const _shopKey = 'user_shop_id';

/// The shop named in a login token, or null.
String? shopIdOf(String? token) {
  try {
    final body = jsonDecode(utf8.decode(base64Url.decode(base64Url.normalize(token!.split('.')[1]))));
    final id = body['shop_id']?.toString() ?? '';
    return id.isEmpty ? null : id;
  } catch (_) {
    return null;
  }
}

/// The shop logged in on this phone. An expired login removes the token, so the shop is also remembered on its own;
/// logging out clears both.
Future<String?> currentShopId() async {
  final prefs = await SharedPreferences.getInstance();
  final id = shopIdOf(prefs.getString(AppConstants.tokenKey));
  if (id == null) return prefs.getString(_shopKey);
  if (id != prefs.getString(_shopKey)) await prefs.setString(_shopKey, id);
  return id;
}
