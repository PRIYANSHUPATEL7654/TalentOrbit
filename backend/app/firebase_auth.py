import json
import os
from pathlib import Path

from firebase_admin import auth, credentials, get_app, initialize_app


def _credential():
    """Service-account credential from inline JSON (hosted) or a file path (local)."""
    from app.config import settings

    if settings.firebase_service_account_json.strip():
        return credentials.Certificate(
            parse_service_account_json(settings.firebase_service_account_json)
        )

    credentials_path = Path(settings.firebase_service_account_path)
    if not credentials_path.is_file():
        raise RuntimeError(
            "Firebase service-account file was not found. "
            "Set FIREBASE_SERVICE_ACCOUNT_PATH or FIREBASE_SERVICE_ACCOUNT_JSON."
        )
    return credentials.Certificate(str(credentials_path))


def parse_service_account_json(raw: str) -> dict:
    """
    Parse a pasted service-account key, tolerating the usual copy/paste noise:
    a byte-order mark, surrounding whitespace, or quotes around the whole JSON.
    Errors describe the value's shape only, never its contents.
    """
    text = raw.strip().lstrip("\ufeff").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"" and text[1:2] == "{":
        text = text[1:-1].strip()
    if text.startswith(("FIREBASE_SERVICE_ACCOUNT_JSON=", "FIREBASE_SERVICE_ACCOUNT_JSON =")):
        text = text.split("=", 1)[1].strip()

    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        first = text[:1]
        shape = (
            "a file path" if first in "/\\" or (len(text) > 2 and text[1:3] in (":\\", ":/"))
            else f"text starting with {first!r}" if first and not first.isalnum()
            else "text starting with a letter or digit"
        )
        raise RuntimeError(
            "FIREBASE_SERVICE_ACCOUNT_JSON is not valid JSON "
            f"(length {len(text)}, looks like {shape}). Paste the entire "
            "service-account file, from the first { to the last }."
        ) from None

    if not isinstance(value, dict) or value.get("type") != "service_account":
        raise RuntimeError(
            "FIREBASE_SERVICE_ACCOUNT_JSON is JSON but not a service-account key."
        )
    return value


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
