
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "TalentOrbit"
    app_version: str = "0.1.0"
    frontend_url: str = "http://localhost:5173"
    database_url: str

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Recruitment management and automation platform.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", tags=["General"])
def root():
    return {
        "application": settings.app_name,
        "version": settings.app_version,
        "message": "TalentOrbit API is running.",
    }


@app.get("/health", tags=["Health"])
def health_check():
    return {
        "status": "healthy",
        "application": settings.app_name,
    }


@app.get("/api/v1", tags=["API"])
def api_info():
    return {
        "message": "TalentOrbit API v1 is ready.",
        "version": settings.app_version,
    }
