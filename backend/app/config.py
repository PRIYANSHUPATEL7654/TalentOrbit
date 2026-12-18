
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

class Settings(BaseSettings):
    app_name: str = "TalentOrbit"
    app_version: str = "0.1.0"
    frontend_url: str = "http://localhost:5173"

    database_url: str
    firebase_service_account_path: str = ""
    # Hosted deployments may pass the service-account JSON directly instead.
    firebase_service_account_json: str = ""
    firebase_project_id: str = ""

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = (
        "http://127.0.0.1:8000/api/v1/gmail/oauth/callback"
    )

    google_token_encryption_key: str = ""
    oauth_state_secret: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    # Optional second Gemini model used only when the main one is overloaded.
    gemini_fallback_model: str = ""
    gemini_max_attempts: int = 3
    gemini_retry_base_seconds: float = 2.0
    gemini_timeout_seconds: float = 120.0

    # Recruitment automation
    assessment_submit_grace_seconds: int = 20
    assessment_violation_debounce_seconds: int = 3
    gmail_message_max_attempts: int = 5
    job_match_max_attempts: int = 5
    delivery_max_attempts: int = 10
    gmail_sync_lock_minutes: int = 15

    # Public token endpoint rate limiting (requests per minute per client)
    public_rate_limit_per_minute: int = 120

    @field_validator("database_url")
    @classmethod
    def _use_psycopg_driver(cls, value: str) -> str:
        # Hosting providers (e.g. Render) issue postgres:// or postgresql:// URLs.
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix):]
        return value

    model_config = SettingsConfigDict(
        env_file=ROOT_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
