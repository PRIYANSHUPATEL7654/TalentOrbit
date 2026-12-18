import json
import os
from pathlib import Path

from firebase_admin import auth, credentials, get_app, initialize_app


def _credential():
    """Service-account credential from inline JSON (hosted) or a file path (local)."""
    from app.config import settings

    if settings.firebase_service_account_json.strip():
        return credentials.Certificate(json.loads(settings.firebase_service_account_json))

    credentials_path = Path(settings.firebase_service_account_path)
    if not credentials_path.is_file():
        raise RuntimeError(
            "Firebase service-account file was not found. "
            "Set FIREBASE_SERVICE_ACCOUNT_PATH or FIREBASE_SERVICE_ACCOUNT_JSON."
        )
    return credentials.Certificate(str(credentials_path))


def get_firebase_app():
    try:
        return get_app()
    except ValueError:
        from app.config import settings

        # Local end-to-end tests run against the Firebase Auth emulator, which
        # needs only a project id. Production never sets this variable.
        if os.getenv("FIREBASE_AUTH_EMULATOR_HOST"):
            return initialize_app(
                options={"projectId": settings.firebase_project_id or "demo-talentorbit"}
            )

        return initialize_app(_credential())


def verify_firebase_id_token(token: str) -> dict:
    return auth.verify_id_token(
        token,
        app=get_firebase_app(),
        check_revoked=True,
        # Fresh cloud hosts can run a few seconds behind Google's clock, which
        # otherwise rejects brand-new tokens as "used too early".
        clock_skew_seconds=10,
    )
