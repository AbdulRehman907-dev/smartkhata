import os
from pydantic import BaseModel

try:
    from pydantic_settings import BaseSettings
except ImportError:
    class BaseSettings(BaseModel):
        pass

def _local_dev_secret() -> str:
    import secrets
    from pathlib import Path
    path = Path(os.getenv("SMART_KHATA_SECRET_FILE", Path.home() / ".smart_khata_dev_secret"))
    try:
        if path.exists():
            key = path.read_text(encoding="utf-8").strip()
            if len(key) >= 32:
                return key
        key = secrets.token_urlsafe(48)
        path.write_text(key, encoding="utf-8")
        print(f"[config] SECRET_KEY not set; using a local development key stored in {path}")
        return key
    except OSError:
        print("[config] SECRET_KEY not set; using a temporary key (logins end when the server restarts)")
        return secrets.token_urlsafe(48)


class Settings(BaseSettings):
    MONGO_URI: str = os.getenv("MONGO_URI", "mongodb://localhost:27017")
    DATABASE_NAME: str = os.getenv("DATABASE_NAME", "smart_khata_db")
    # Never a built-in key (SRS 5.2): use SECRET_KEY from the environment, or a
    # random per-machine key kept outside the repository for local development.
    SECRET_KEY: str = os.getenv("SECRET_KEY") or _local_dev_secret()
    ALGORITHM: str = os.getenv("ALGORITHM", "HS256")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "1440"))
    # Version of the APK this server hands out (must match smart_khata_app/pubspec.yaml).
    APP_VERSION_CODE: int = int(os.getenv("APP_VERSION_CODE", "14"))
    APP_VERSION_NAME: str = os.getenv("APP_VERSION_NAME", "1.0.0")

    class Config:
        # smart_khata_backend/.env, whatever folder the server is started from
        env_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
        extra = "ignore"

settings = Settings()
