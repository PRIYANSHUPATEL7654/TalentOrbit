from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "TalentOrbit"
    app_version: str = "0.1.0"
    frontend_url: str = "http://localhost:5173"
    database_url: str
    firebase_service_account_path: str

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
