
import logging

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.firebase_auth import verify_firebase_id_token
from app.models import User
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

logger = logging.getLogger(__name__)

bearer_scheme = HTTPBearer(auto_error=False)

def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Verify the Firebase token and load the active TalentOrbit user."""

    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="A valid Bearer token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials

    try:
        firebase_user = verify_firebase_id_token(token)
    except Exception as exc:
        # The cause (bad server credentials vs. a bad token) matters for
        # operators; the token itself is never logged.
        logger.warning(
            "Firebase token verification failed: %s: %s",
            type(exc).__name__,
            str(exc)[:300],
        )
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired Firebase token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None

    firebase_uid = firebase_user.get("uid")
    email = firebase_user.get("email")

    if not firebase_uid or not email:
        raise HTTPException(
            status_code=401,
            detail="The Firebase token does not contain the required identity.",
        )

    user = db.scalar(
        select(User).where(User.firebase_uid == firebase_uid)
    )

    if user is None or user.email.lower() != email.lower():
        raise HTTPException(
            status_code=403,
            detail="No matching TalentOrbit profile exists.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=403,
            detail="Your TalentOrbit account is inactive or awaiting approval.",
        )

    return user

def require_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    """Allow only active users whose database role is admin."""

    if current_user.role != "admin":
        raise HTTPException(
            status_code=403,
            detail="Administrator permissions are required.",
        )

    return current_user

def require_hr(
    current_user: User = Depends(get_current_user),
) -> User:
    """Allow only active users whose database role is HR."""

    if current_user.role != "hr":
        raise HTTPException(
            status_code=403,
            detail="HR permissions are required.",
        )

    return current_user