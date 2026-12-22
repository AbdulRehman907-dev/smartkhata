import 'phone_abi_stub.dart' if (dart.library.ffi) 'phone_abi_io.dart';
import 'dart:io';
import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;
import 'package:path_provider/path_provider.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:url_launcher/url_launcher.dart';
import 'api_client.dart';
import 'constants.dart';

class AppUpdateManager {
  static Future<void> checkForUpdate(BuildContext context, {bool showNoUpdateMessage = false}) async {
    // APK updates are for the Android app; the web build would offer one on every start.
    if (kIsWeb) {
      if (showNoUpdateMessage) {
        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
          content: Text('اپ ڈیٹ صرف اینڈرائیڈ ایپ کے لیے ہے۔ (Updates are for the Android app.)'),
        ));
      }
      return;
    }
    try {
      final client = ApiClient();
      // One APK per phone type since build 14: the server sends the one this phone can install
      final abi = phoneAbi();
      final data = await client.get(abi == null ? '/app/version' : '/app/version?abi=$abi');
      if (data is! Map) return;

      final serverVersionCode = data['version_code'] as int? ?? 1;
      final serverVersion = data['current_version'] as String? ?? '1.0.0';
      final downloadUrl = data['download_url'] as String? ?? '/api/app/download';
      final releaseNotesUr = data['release_notes_ur'] as String? ?? 'نیا ورژن دستیاب ہے!';
      final releaseNotesEn = data['release_notes_en'] as String? ?? 'New update available.';
      final sizeMb = (data['file_size_mb'] ?? 50.4).toString();
      final sha256Hex = (data['sha256'] as String?)?.toLowerCase();

      if (serverVersionCode > AppConstants.appVersionCode) {
        if (!context.mounted) return;
        showUpdateDialog(
          context,
          serverVersion: serverVersion,
          serverVersionCode: serverVersionCode,
          downloadUrl: downloadUrl,
          releaseNotesUr: releaseNotesUr,
          releaseNotesEn: releaseNotesEn,
          sizeMb: sizeMb,
          sha256Hex: sha256Hex,
        );
      } else if (showNoUpdateMessage) {
        if (!context.mounted) return;
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'آپ کا ایپ تازہ ترین ورژن (v${AppConstants.appVersion}, Build ${AppConstants.appVersionCode}) پر ہے۔',
              style: GoogleFonts.inter(fontWeight: FontWeight.bold),
            ),
            backgroundColor: AppConstants.deepEmerald,
          ),
        );
      }
    } catch (_) {
      if (showNoUpdateMessage && context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('اپ ڈیٹ چیک نہیں ہو سکی۔ سرور کنکشن چیک کریں۔'),
            backgroundColor: AppConstants.alertRed,
          ),
        );
      }
    }
  }

  @visibleForTesting
  static void showUpdateDialog(
    BuildContext context, {
    required String serverVersion,
    required int serverVersionCode,
    required String downloadUrl,
    required String releaseNotesUr,
    required String releaseNotesEn,
    required String sizeMb,
    String? sha256Hex,
  }) {
    showDialog(
      context: context,
      barrierDismissible: true,
      builder: (ctx) => AlertDialog(
        scrollable: true,
        backgroundColor: AppConstants.surfaceWhite,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        title: Row(
          children: [
            Container(
              padding: const EdgeInsets.all(8),
              decoration: BoxDecoration(
                color: AppConstants.softGreenChip,
                borderRadius: BorderRadius.circular(10),
              ),
              child: const Icon(Icons.wifi_protected_setup_rounded, color: AppConstants.deepEmerald, size: 26),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'وائرلیس اپ ڈیٹ دستیاب ہے!',
                    style: GoogleFonts.instrumentSerif(fontWeight: FontWeight.bold, fontSize: 22, color: AppConstants.charcoal),
                  ),
                  Text(
                    'Wireless Update (No Cable Needed)',
                    style: GoogleFonts.inter(fontSize: 11, color: AppConstants.textMuted),
                  ),
                ],
              ),
            ),
          ],
        ),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Wrap(
              spacing: 10,
              runSpacing: 8,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                  decoration: BoxDecoration(
                    color: AppConstants.creamBg,
                    borderRadius: BorderRadius.circular(8),
                    border: Border.all(color: AppConstants.softBorder),
                  ),
                  child: Text(
                    'v${AppConstants.appVersion} (Build ${AppConstants.appVersionCode}) ➔ v$serverVersion (Build $serverVersionCode)',
                    style: GoogleFonts.inter(fontWeight: FontWeight.bold, fontSize: 13, color: AppConstants.deepEmerald),
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                  decoration: BoxDecoration(
                    color: Colors.grey.shade100,
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Text('$sizeMb MB', style: GoogleFonts.inter(fontSize: 12, fontWeight: FontWeight.w600, color: AppConstants.textMuted)),
                ),
              ],
            ),
            const SizedBox(height: 14),
            Container(
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: AppConstants.creamBg.withValues(alpha: 0.5),
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: AppConstants.softBorder),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    releaseNotesUr,
                    style: GoogleFonts.inter(fontSize: 13.5, fontWeight: FontWeight.w600, color: AppConstants.charcoal, height: 1.4),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    releaseNotesEn,
                    style: GoogleFonts.inter(fontSize: 11.5, color: AppConstants.textMuted, height: 1.3),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                const Icon(Icons.check_circle_outline, color: AppConstants.deepEmerald, size: 16),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(
                    'آپ کا تمام سابقہ ریکارڈ محفوظ رہے گا (Zero data loss)',
                    style: GoogleFonts.inter(fontSize: 11, color: AppConstants.deepEmerald, fontWeight: FontWeight.w600),
                  ),
                ),
              ],
            ),
          ],
        ),
        actionsPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: Text('بعد میں (Later)', style: GoogleFonts.inter(color: AppConstants.textMuted)),
          ),
          ElevatedButton.icon(
            onPressed: () async {
              Navigator.of(ctx).pop();
              // Same server that sent the version and checksum (custom URL or fallback).
              String base = ApiClient.lastWorkingBase ?? AppConstants.baseUrl;
              if (base.endsWith('/api')) {
                base = base.substring(0, base.length - 4);
              } else if (base.endsWith('/api/')) {
                base = base.substring(0, base.length - 5);
              }
              final fullUrl = downloadUrl.startsWith('http') ? downloadUrl : '$base$downloadUrl';
              await _downloadVerifyAndInstall(context, fullUrl, sha256Hex);
            },
            icon: const Icon(Icons.download_for_offline_rounded, color: Colors.white, size: 18),
            label: Text(
              'اپ ڈیٹ کریں (Update Now)',
              style: GoogleFonts.inter(fontWeight: FontWeight.bold, color: Colors.white),
            ),
            style: ElevatedButton.styleFrom(
              backgroundColor: AppConstants.deepEmerald,
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
            ),
          ),
        ],
      ),
    );
  }

  static const _installer = MethodChannel('com.smartkhata.app/installer');

  static void _say(BuildContext context, String msg, {bool error = false}) {
    if (!context.mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      content: Text(msg, style: GoogleFonts.inter(fontWeight: FontWeight.bold)),
      backgroundColor: error ? AppConstants.alertRed : AppConstants.deepEmerald,
      duration: const Duration(seconds: 5),
    ));
  }

  /// SRS FR-16: download the APK, verify its SHA-256 checksum against the value
  /// published by the server, and only then open the Android installer, which
  /// asks the user to confirm. A file that does not match is deleted.
  static Future<void> _downloadVerifyAndInstall(BuildContext context, String url, String? expectedSha256) async {
    if (kIsWeb || !Platform.isAndroid) {
      // Other platforms: open the download in the browser.
      await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);
      return;
    }
    _say(context, 'اپ ڈیٹ ڈاؤن لوڈ ہو رہی ہے... (Downloading update)');
    File? file;
    try {
      final res = await http.get(Uri.parse(url)).timeout(const Duration(minutes: 10));
      if (res.statusCode != 200) {
        throw Exception('Download failed (HTTP ${res.statusCode})');
      }
      final dir = Directory('${(await getTemporaryDirectory()).path}/updates');
      await dir.create(recursive: true);
      file = File('${dir.path}/smart_khata_update.apk');
      await file.writeAsBytes(res.bodyBytes, flush: true);

      final actual = sha256.convert(res.bodyBytes).toString();
      if (expectedSha256 == null || expectedSha256.isEmpty) {
        await file.delete();
        throw Exception('The server did not provide a checksum, so the update was not installed.');
      }
      if (actual != expectedSha256) {
        await file.delete();
        throw Exception('Checksum mismatch: the download is damaged or was changed. Nothing was installed.');
      }
      await _installer.invokeMethod('installApk', {'path': file.path});
    } catch (e) {
      if (context.mounted) _say(context, '⚠️ ${e.toString().replaceFirst('Exception: ', '')}', error: true);
    }
  }
}
