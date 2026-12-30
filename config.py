import os
import secrets
from datetime import timedelta
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"
INSTANCE_DIR.mkdir(exist_ok=True)


def _load_secret_key():
    """优先使用环境变量；否则把随机密钥保存在 instance/secret_key 中。

    密钥必须保持不变，否则重启服务后“记住我”的 Cookie 会全部失效。
    """
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    key_file = INSTANCE_DIR / "secret_key"
    if key_file.exists():
        key = key_file.read_text(encoding="utf-8").strip()
        if key:
            return key

    key = secrets.token_hex(32)
    key_file.write_text(key, encoding="utf-8")
    return key


class Config:
    SECRET_KEY = _load_secret_key()

    # 默认把 SQLite 数据库放在 instance/chat.db 中。
    SQLALCHEMY_DATABASE_URI = (
        os.environ.get("CHAT_DATABASE_URI")
        or f"sqlite:///{(INSTANCE_DIR / 'chat.db').as_posix()}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    UPLOAD_FOLDER = os.environ.get("CHAT_UPLOAD_FOLDER") or str(BASE_DIR / "uploads")
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024
    ALLOWED_EXTENSIONS = {
        "txt", "md", "csv", "json", "pdf",
        "png", "jpg", "jpeg", "gif", "webp",
        "doc", "docx", "xls", "xlsx", "ppt", "pptx",
        "zip", "rar", "7z",
        "mp3", "wav", "mp4",
    }

    # 勾选“记住我”后，登录状态保持 7 天。
    REMEMBER_COOKIE_DURATION = timedelta(days=7)
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    # 本地 HTTP 开发时保持 False；如果以后启用 HTTPS，请设置环境变量
    # CHAT_COOKIE_SECURE=1，避免浏览器拒绝 Secure Cookie。
    COOKIE_SECURE = os.environ.get("CHAT_COOKIE_SECURE", "0") == "1"
    SESSION_COOKIE_SECURE = COOKIE_SECURE
    REMEMBER_COOKIE_SECURE = COOKIE_SECURE
