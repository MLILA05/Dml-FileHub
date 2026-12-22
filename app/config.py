import os
from dotenv import load_dotenv

load_dotenv()
from dataclasses import dataclass

@dataclass(frozen=True)
class Settings:
    admin_ids: str = os.getenv("ADMIN_IDS", "")
    mongodb_uri: str = os.getenv("MONGODB_URI", "")
    mongodb_database: str = os.getenv("MONGODB_DATABASE", "dml_filehub")
    bot_mode: str = os.getenv("BOT_MODE", "webhook").strip().lower()
    bot_token: str = os.getenv("BOT_TOKEN", "")
    webhook_base_url: str = os.getenv("WEBHOOK_BASE_URL", "").rstrip("/")
    webhook_secret: str = os.getenv("WEBHOOK_SECRET", "")
    max_file_size_mb: int = int(os.getenv("MAX_FILE_SIZE_MB", "20"))
    processing_timeout_seconds: int = int(os.getenv("PROCESSING_TIMEOUT_SECONDS", "120"))
    max_concurrent_jobs: int = int(os.getenv("MAX_CONCURRENT_JOBS", "1"))

settings = Settings()
