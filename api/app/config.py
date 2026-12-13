"""Settings, read from environment variables (see .env.example)."""

from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    supabase_url: str
    # Origin of the Next.js app; the only origin allowed by CORS.
    web_origin: str = "http://localhost:3000"
    jwt_audience: str = "authenticated"

    # Postgres: use Supabase's pooler (Supavisor) connection string.
    database_url: str = ""
    # Migrations need a session (not transaction-pooled) connection for their advisory lock:
    # Supabase's "Session pooler" URL. Falls back to DATABASE_URL.
    migrate_database_url: str = ""

    # Cloudflare R2 (S3-compatible). Token must be scoped to this one bucket.
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket: str = ""

    # Transcription (Groq's OpenAI-compatible Whisper endpoint).
    groq_api_key: str = ""
    groq_model: str = "whisper-large-v3-turbo"

    # Scanned PDFs: Tesseract language codes, e.g. "eng+ara".
    ocr_languages: str = "eng"
    # LibreOffice binary; found automatically when empty.
    soffice_bin: str = ""

    # Operations
    environment: str = "development"  # development | staging | production
    # The deployed git commit; Railway provides RAILWAY_GIT_COMMIT_SHA automatically.
    release: str = Field("", validation_alias=AliasChoices("RELEASE", "RAILWAY_GIT_COMMIT_SHA"))
    log_format: str = "text"  # "json" in deployed environments (one JSON object per line)
    log_level: str = "INFO"
    # Most storage one account may use (all its files together). Change without a release.
    user_storage_limit_mb: int = 500
    # Error tracking: errors are reported to Sentry only when a DSN is set.
    sentry_dsn: str = ""

    @property
    def jwt_issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"

    @property
    def jwks_url(self) -> str:
        return f"{self.jwt_issuer}/.well-known/jwks.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
