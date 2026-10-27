import logging
from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.firebase_auth import verify_firebase_id_token
from app.models import User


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


@app.get("/api/v1/auth/me", tags=["Authentication"])
def get_my_profile(
    authorization: str = Header(),
    db: Session = Depends(get_db),
):
    scheme, separator, token = authorization.partition(" ")

    if not separator or scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid Bearer token is required.",
        )

    try:
        firebase_user = verify_firebase_id_token(token.strip())
    except Exception:
        logging.exception("Firebase ID-token verification failed")
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired Firebase token.",
        ) from None

    firebase_uid = firebase_user.get("uid")
    email = firebase_user.get("email")

    if not firebase_uid or not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Firebase account is missing required identity details.",
        )

    email = email.lower()

    user = db.scalar(
        select(User).where(User.firebase_uid == firebase_uid)
    )

    if user is None:
        existing_email_user = db.scalar(
            select(User).where(User.email == email)
        )

        if existing_email_user is not None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account identity mismatch. Contact an administrator.",
            )

        user = User(
            firebase_uid=firebase_uid,
            email=email,
            full_name=(
                firebase_user.get("name") or email.split("@")[0]
            )[:150],
            role="hr",
            is_active=False,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

    if not user.is_active:
        return {
            "authenticated": True,
            "approved": False,
            "message": "Your account is awaiting HR administrator approval.",
            "user": {
                "id": user.id,
                "email": user.email,
                "full_name": user.full_name,
                "role": user.role,
                "is_active": user.is_active,
            },
        }

    return {
        "authenticated": True,
        "approved": True,
        "user": {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "is_active": user.is_active,
        },
    }
