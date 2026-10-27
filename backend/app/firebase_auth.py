from pathlib import Path

import firebase_admin
from firebase_admin import auth, credentials, get_app, initialize_app


def get_firebase_app():
    try:
        return get_app()
    except ValueError:
        from app.config import settings

        credentials_path = Path(settings.firebase_service_account_path)

        if not credentials_path.is_file():
            raise RuntimeError(
                "Firebase service-account file was not found. "
                "Check FIREBASE_SERVICE_ACCOUNT_PATH in the root .env."
            )

        credential = credentials.Certificate(str(credentials_path))
        return initialize_app(credential)


def verify_firebase_id_token(token: str) -> dict:
    return auth.verify_id_token(
        token,
        app=get_firebase_app(),
        check_revoked=True,
    )
