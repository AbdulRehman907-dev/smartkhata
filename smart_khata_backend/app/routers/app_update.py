import os
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from typing import Optional
import hashlib
from pydantic import BaseModel

from app.config import settings

router = APIRouter(tags=["OTA App Updates"])

# Two kinds of APK since build 14 (22 Dec 2026):
#  * smart_khata.apk fits every ARM phone, 32 and 64-bit. Apps before build 14 do not say their phone type, and many
#    cheaper phones are 32-bit, so whoever does not say gets this one.
#  * smart_khata-<abi>.apk (flutter build apk --split-per-abi) is about half the size, for one phone type (?abi=).
#    Without one, the phone gets the APK that fits every phone.
# A local build comes before the copy committed for the cloud server (version set by APP_VERSION_CODE).
ABIS = ("arm64-v8a", "armeabi-v7a")
_BUILD = Path(__file__).resolve().parent.parent.parent.parent / "smart_khata_app" / "build" / "app" / "outputs" / "flutter-apk"
_STATIC = Path(__file__).resolve().parent.parent / "static"


def apk_paths(abi: Optional[str] = None):
    own = [_BUILD / f"app-{abi}-release.apk", _STATIC / f"smart_khata-{abi}.apk"] if abi in ABIS else []
    return own + [_BUILD / "app-release.apk", _STATIC / "smart_khata.apk"]


class AppVersionResponse(BaseModel):
    app_name: str = "Smart Khata"
    current_version: str = "1.0.0"
    version_code: int = 2
    download_url: str = "/api/app/download"
    release_notes_ur: str = "آواز اب چیزوں کے پنجابی اور عام نام بھی سمجھتی ہے ('chol'، 'khand'، 'loon')، اور آپ ہر چیز کے اپنے نام لکھ سکتے ہیں۔ پاؤ، چھٹانک، من، انڈوں کی ٹرے اور '100 rupay ki cheeni' بھی۔ نئی فروخت میں رعایت آواز سے، اور ایک چیز کی جگہ دوسری۔ ایپ کا ڈاؤن لوڈ بھی چھوٹا ہو گیا۔"
    release_notes_en: str = "Voice now knows Punjabi and everyday product names ('chol', 'khand', 'loon'), and you can add your own names to a product. It also understands pao, chatank, maund, a tray of eggs and '100 rupay ki cheeni'. In New Sale you can give a discount or swap an item by voice. The app is also a smaller download."
    file_size_mb: float = 50.4
    is_critical: bool = False
    sha256: Optional[str] = None  # the app checks the downloaded APK against this (SRS FR-16)

_sha_cache: dict = {}


def apk_sha256(path: Path) -> str:
    """SHA-256 of the APK, cached until the file changes (one entry per APK)."""
    stat = path.stat()
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if key not in _sha_cache:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        if len(_sha_cache) > 8:
            _sha_cache.clear()
        _sha_cache[key] = h.hexdigest()
    return _sha_cache[key]


def get_apk_file_and_size(abi: Optional[str] = None):
    for p in apk_paths(abi):
        if p.exists():
            size_mb = round(p.stat().st_size / (1024 * 1024), 1)
            return p, size_mb
    return None, 50.4

@router.get("/api/app/version", response_model=AppVersionResponse)
async def get_app_version(abi: Optional[str] = None):
    """Returns the latest available mobile app version metadata for OTA checks (for the phone type `abi`)."""
    apk_path, size_mb = get_apk_file_and_size(abi) if abi else get_apk_file_and_size()
    has_apk = bool(apk_path and apk_path.exists())
    # Announce a version only when its APK can be downloaded; otherwise every phone
    # is offered an update that ends in "Download failed (HTTP 404)". Set
    # APP_VERSION_CODE / APP_VERSION_NAME to match pubspec.yaml when you ship an APK.
    return AppVersionResponse(
        sha256=apk_sha256(apk_path) if has_apk else None,
        current_version=settings.APP_VERSION_NAME if has_apk else "0",
        version_code=settings.APP_VERSION_CODE if has_apk else 0,
        download_url=f"/api/app/download?abi={abi}" if abi in ABIS else "/api/app/download",
        release_notes_ur="آواز اب چیزوں کے پنجابی اور عام نام بھی سمجھتی ہے ('chol'، 'khand'، 'loon')، اور آپ ہر چیز کے اپنے نام لکھ سکتے ہیں۔ پاؤ، چھٹانک، من، انڈوں کی ٹرے اور '100 rupay ki cheeni' بھی۔ نئی فروخت میں رعایت آواز سے، اور ایک چیز کی جگہ دوسری۔ ایپ کا ڈاؤن لوڈ بھی چھوٹا ہو گیا۔",
        release_notes_en="Voice now knows Punjabi and everyday product names ('chol', 'khand', 'loon'), and you can add your own names to a product. It also understands pao, chatank, maund, a tray of eggs and '100 rupay ki cheeni'. In New Sale you can give a discount or swap an item by voice. The app is also a smaller download.",
        file_size_mb=size_mb,
        is_critical=False
    )

@router.get("/api/app/download")
@router.head("/api/app/download")
async def download_latest_apk(abi: Optional[str] = None):
    """Directly streams the latest compiled APK (for the phone type `abi`) over Wi-Fi / Cellular data."""
    apk_path, _ = get_apk_file_and_size(abi) if abi else get_apk_file_and_size()
    if apk_path and apk_path.exists():
        return FileResponse(
            path=str(apk_path),
            media_type="application/vnd.android.package-archive",
            filename="smart_khata_latest.apk"
        )
    raise HTTPException(status_code=404, detail="APK file not found on server. Build the APK first.")

@router.get("/update", response_class=HTMLResponse)
@router.get("/download", response_class=HTMLResponse)
async def update_portal(request: Request):
    """Provides a mobile-friendly web portal to download or update the APK wirelessly."""
    apk_path, size_mb = get_apk_file_and_size()
    small_path, small_mb = get_apk_file_and_size("arm64-v8a")
    small_link = (f'<p style="text-align:center;margin-top:12px;font-size:13px"><a href="/api/app/download?abi=arm64-v8a" download>'
                  f'نئے (64-bit) فون کے لیے چھوٹی فائل ({small_mb} MB)</a></p>') if small_path != apk_path else ""
    
    html = f"""<!DOCTYPE html>
<html lang="ur" dir="rtl">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Smart Khata - وائرلیس ایپ اپ ڈیٹ (Wireless App Update)</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&family=Noto+Nastaliq+Urdu:wght@500;700&display=swap" rel="stylesheet">
    <style>
        :root {{
            --emerald: #0F5132;
            --emerald-hover: #0a3822;
            --sage: #7DA37D;
            --cream: #F7F3EB;
            --surface: #FFFFFF;
            --charcoal: #1C1C1C;
            --muted: #6B7280;
            --border: #E5E7EB;
            --chip-bg: #E6F2ED;
        }}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            font-family: 'Inter', sans-serif;
            background-color: var(--cream);
            color: var(--charcoal);
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 24px 16px;
        }}
        .card {{
            background: var(--surface);
            max-width: 520px;
            width: 100%;
            border-radius: 24px;
            box-shadow: 0 16px 40px rgba(15, 81, 50, 0.08);
            border: 1px solid var(--border);
            padding: 32px 28px;
            text-align: center;
        }}
        .badge-logo {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 64px;
            height: 64px;
            background: var(--emerald);
            color: white;
            border-radius: 18px;
            font-size: 32px;
            margin-bottom: 20px;
            box-shadow: 0 8px 20px rgba(15, 81, 50, 0.25);
        }}
        h1 {{
            font-size: 26px;
            font-weight: 800;
            color: var(--charcoal);
            margin-bottom: 6px;
        }}
        .tagline {{
            color: var(--muted);
            font-size: 14px;
            margin-bottom: 22px;
        }}
        .version-row {{
            display: flex;
            justify-content: center;
            gap: 10px;
            margin-bottom: 24px;
        }}
        .pill {{
            background: var(--chip-bg);
            color: var(--emerald);
            font-weight: 700;
            font-size: 13px;
            padding: 6px 14px;
            border-radius: 20px;
        }}
        .pill-size {{
            background: #F3F4F6;
            color: var(--muted);
        }}
        .notes-box {{
            background: #FAFAFA;
            border: 1px solid var(--border);
            border-radius: 16px;
            padding: 16px 18px;
            text-align: right;
            margin-bottom: 24px;
            font-size: 13.5px;
            line-height: 1.6;
        }}
        .notes-box h3 {{
            color: var(--emerald);
            font-size: 14px;
            margin-bottom: 6px;
            display: flex;
            align-items: center;
            gap: 6px;
        }}
        .btn-download {{
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 10px;
            background: var(--emerald);
            color: white;
            text-decoration: none;
            font-weight: 700;
            font-size: 16px;
            padding: 16px 24px;
            border-radius: 14px;
            transition: all 0.2s ease;
            box-shadow: 0 8px 20px rgba(15, 81, 50, 0.2);
            width: 100%;
        }}
        .btn-download:hover {{
            background: var(--emerald-hover);
            transform: translateY(-2px);
        }}
        .steps {{
            margin-top: 26px;
            text-align: right;
            border-top: 1px solid var(--border);
            padding-top: 20px;
        }}
        .steps h4 {{
            font-size: 13px;
            color: var(--muted);
            margin-bottom: 12px;
            text-transform: uppercase;
            letter-spacing: 0.5px;
        }}
        .step-item {{
            display: flex;
            align-items: flex-start;
            gap: 12px;
            margin-bottom: 10px;
            font-size: 13px;
            color: var(--charcoal);
        }}
        .step-num {{
            background: var(--emerald);
            color: white;
            width: 22px;
            height: 22px;
            border-radius: 50%;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 11px;
            font-weight: bold;
            flex-shrink: 0;
            margin-top: 2px;
        }}
        .footer {{
            margin-top: 18px;
            font-size: 11.5px;
            color: var(--muted);
        }}
    </style>
</head>
<body>
    <div class="card">
        <div class="badge-logo">🏪</div>
        <h1>اسمارٹ کھاتہ ایپ اپ ڈیٹ</h1>
        <p class="tagline">Smart Khata Wireless Over-The-Air Update</p>
        
        <div class="version-row">
            <span class="pill">ورژن v{settings.APP_VERSION_NAME} (Build {settings.APP_VERSION_CODE})</span>
            <span class="pill pill-size">سائز: {size_mb} MB</span>
        </div>

        <div class="notes-box">
            <h3>✨ نئے فیچرز اور تبدیلیاں:</h3>
            <p>• بغیر تار (وائرلیس) بیک اینڈ سرور سے خودکار اپ ڈیٹ</p>
            <p>• وائس کمانڈ خاموشی ڈیٹیکشن (مائیک 1.6 سیکنڈ بعد خود بند ہوتا ہے)</p>
            <p>• گاہکوں کا کھاتہ، ادھار اور بلنگ میں اردو وائس اسسٹنٹ</p>
            <p>• تمام سابقہ آف لائن کسٹمر ڈیٹا محفوظ رہے گا</p>
        </div>

        <a href="/api/app/download" class="btn-download" download>
            <span>📥</span>
            <span>ایپ ڈاؤن لوڈ کریں (Download APK)</span>
        </a>
        {small_link}

        <div class="steps">
            <h4>تار کے بغیر انسٹال کرنے کا آسان طریقہ:</h4>
            <div class="step-item">
                <span class="step-num">1</span>
                <div>ڈاؤن لوڈ مکمل ہونے پر نوٹیفکیشن بار پر کلک کریں۔</div>
            </div>
            <div class="step-item">
                <span class="step-num">2</span>
                <div>اگر پوچھا جائے تو "Allow from this source" کو آن کریں۔</div>
            </div>
            <div class="step-item">
                <span class="step-num">3</span>
                <div><strong>"Update"</strong> پر کلک کریں۔ آپ کا تمام ریکارڈ بغیر کیبل محفوظ رہے گا!</div>
            </div>
        </div>

        <div class="footer">
            Final Year Project (FYP) • Kiryana AI Management System
        </div>
    </div>
</body>
</html>"""
    return HTMLResponse(content=html)
