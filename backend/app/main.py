import logging
import os
from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data_retention import purge_processed_data
from app.config import settings
from app.database import get_db
from app.firebase_auth import verify_firebase_id_token
from app.recruitment import router as recruitment_router
from app.assessment import router as assessment_router
from app.email_inbox import router as email_inbox_router
from app.offers import router as offers_router
from app.gmail_inbox_processing_service import process_gmail_inbox_message
from app.recovery_service import run_recruitment_recovery
from app.job_matching_service import begin_sync_run
from sqlalchemy import or_, update

from datetime import datetime, timedelta, timezone
from sqlalchemy.dialects.postgresql import insert as pg_insert

from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

from app.dependencies import require_admin, require_hr
from app.gmail_service import (
    generate_authorization_url,
    exchange_authorization_code,
    encrypt_refresh_token,
    build_authenticated_gmail_service,
    list_inbox_messages,
    get_message_metadata,
)
from app.models import User, GmailConnection, GmailMessage
import secrets

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Recruitment management and automation platform.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(recruitment_router)
app.include_router(assessment_router)
app.include_router(email_inbox_router)
app.include_router(offers_router)

def get_oauth_serializer():
    if not settings.oauth_state_secret:
        raise RuntimeError("OAuth state secret is not configured.")

    return URLSafeTimedSerializer(
        settings.oauth_state_secret,
        salt="talentorbit-gmail-oauth",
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
        # Set by the hosting platform (Render: RENDER_GIT_COMMIT); lets the
        # deploy pipeline confirm the new backend is live before the frontend.
        "commit": os.getenv("RENDER_GIT_COMMIT") or os.getenv("APP_COMMIT") or None,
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

@app.get("/api/v1/gmail/connect", tags=["Gmail"])
def connect_gmail(current_user: User = Depends(require_hr)):
    code_verifier = secrets.token_urlsafe(64)

    serializer = get_oauth_serializer()
    signed_state = serializer.dumps({
        "user_id": current_user.id,
        "code_verifier": code_verifier,
    })

    authorization_url = generate_authorization_url(
        state=signed_state,
        code_verifier=code_verifier,
    )

    return {
        "authorization_url": authorization_url,
        "message": "Continue to Google to connect your Gmail account.",
    }
@app.get("/api/v1/gmail/oauth/callback", tags=["Gmail"])
def gmail_oauth_callback(
    state: str,
    code: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
):
    """Handle Google's OAuth response and save the HR Gmail connection."""

    if error:
        raise HTTPException(
            status_code=400,
            detail="Google Gmail authorization was cancelled or denied.",
        )

    if not code:
        raise HTTPException(
            status_code=400,
            detail="Google did not return an authorization code.",
        )

    try:
        payload = get_oauth_serializer().loads(
            state,
            max_age=600,
        )
    except SignatureExpired:
        raise HTTPException(
            status_code=400,
            detail="Gmail authorization expired. Please reconnect.",
        ) from None
    except BadSignature:
        raise HTTPException(
            status_code=400,
            detail="Invalid Gmail authorization state.",
        ) from None

    user_id = payload.get("user_id")

    if not isinstance(user_id, int):
        raise HTTPException(
            status_code=400,
            detail="Invalid HR account in authorization state.",
        )

    hr_user = db.scalar(
        select(User).where(
            User.id == user_id,
            User.role == "hr",
            User.is_active.is_(True),
        )
    )

    if hr_user is None:
        raise HTTPException(
            status_code=403,
            detail="The HR account is inactive or unavailable.",
        )

    try:
        code_verifier = payload.get("code_verifier")

        if not isinstance(code_verifier, str) or not code_verifier:
            raise HTTPException(400, "Missing OAuth code verifier. Please reconnect.")

        google_data = exchange_authorization_code(
            authorization_code=code,
            state=state,
            code_verifier=code_verifier,
        )

    except Exception:
        logging.exception("Gmail OAuth token exchange failed")
        raise HTTPException(
            status_code=400,
            detail="Could not complete Gmail authorization. Please reconnect.",
        ) from None

    connection = db.scalar(
        select(GmailConnection).where(
            GmailConnection.user_id == hr_user.id
        )
    )

    if connection is None:
        connection = GmailConnection(
            user_id=hr_user.id,
            gmail_address=google_data["gmail_address"],
            encrypted_refresh_token=encrypt_refresh_token(
                google_data["refresh_token"]
            ),
            scopes=list(google_data["scopes"]),
            # Only messages received after the mailbox was connected are
            # ever considered; old Gmail history is never imported.
            recruitment_sync_started_at=datetime.now(timezone.utc),
        )
        db.add(connection)
    else:
        connection.gmail_address = google_data["gmail_address"]
        connection.encrypted_refresh_token = encrypt_refresh_token(
            google_data["refresh_token"]
        )
        connection.scopes = list(google_data["scopes"])

    try:
        db.commit()
    except Exception:
        db.rollback()
        logging.exception("Failed to save Gmail connection")
        raise HTTPException(
            status_code=500,
            detail="Gmail was authorized but its connection could not be saved.",
        ) from None

    return RedirectResponse(
        url=f"{settings.frontend_url.rstrip('/')}/",
        status_code=303,
    )

@app.get("/api/v1/gmail/status", tags=["Gmail"])
def gmail_connection_status(
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    connection = db.scalar(
        select(GmailConnection).where(
            GmailConnection.user_id == current_user.id
        )
    )

    if connection is None:
        return {
            "connected": False,
            "gmail_address": None,
        }

    return {
        "connected": True,
        "gmail_address": connection.gmail_address,
        "connected_at": connection.connected_at,
        "can_send": "https://www.googleapis.com/auth/gmail.send"
        in (connection.scopes or []),
        "activation_cutoff": connection.recruitment_sync_started_at,
        "last_sync_started_at": connection.last_sync_started_at,
        "last_sync_completed_at": connection.last_sync_completed_at,
        "last_sync_status": connection.last_sync_status,
        "last_sync_error": connection.last_sync_error,
    }



def _acquire_sync_lock(db: Session, connection: GmailConnection) -> bool:
    """Allow only one synchronization per mailbox at a time."""

    now = datetime.now(timezone.utc)
    acquired = db.execute(
        update(GmailConnection)
        .where(
            GmailConnection.id == connection.id,
            or_(
                GmailConnection.sync_locked_until.is_(None),
                GmailConnection.sync_locked_until < now,
            ),
        )
        .values(
            sync_locked_until=now + timedelta(minutes=settings.gmail_sync_lock_minutes),
            last_sync_started_at=now,
            last_sync_status="running",
        )
        .execution_options(synchronize_session=False)
    ).rowcount
    db.commit()
    db.refresh(connection)
    return acquired == 1


def _record_sync_outcome(
    db: Session,
    connection_id: int,
    status_value: str,
    stats: dict | None = None,
    error_message: str | None = None,
) -> None:
    try:
        db.rollback()
        connection = db.get(GmailConnection, connection_id)
        if connection is None:
            return
        connection.sync_locked_until = None
        connection.last_sync_status = status_value
        connection.last_sync_error = error_message
        if stats is not None:
            connection.last_sync_stats = stats
        if status_value != "failed":
            connection.last_sync_completed_at = datetime.now(timezone.utc)
        db.commit()
    except Exception:
        db.rollback()
        logging.exception("Could not record Gmail sync outcome")


@app.post("/api/v1/gmail/sync", tags=["Gmail"])
def sync_gmail_messages(
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    """
    Synchronize new recruitment emails and run the autonomous pipeline.

    - Never imports history from before the activation cutoff.
    - Looks back at most two days to recover messages missed by a failed sync.
    - Independently retries previously registered pending/failed messages,
      even when they are older than the two-day window.
    - Each message is isolated: one failure never blocks the others.
    - Finishes with a recovery sweep for evaluations, invitations and offers.
    """

    connection = db.scalar(
        select(GmailConnection).where(
            GmailConnection.user_id == current_user.id
        )
    )

    if connection is None:
        raise HTTPException(
            status_code=400,
            detail="Please connect your Gmail account before synchronizing.",
        )

    if not _acquire_sync_lock(db, connection):
        raise HTTPException(
            status_code=409,
            detail="A Gmail synchronization is already running. Please wait.",
        )

    connection_id = connection.id
    begin_sync_run()

    try:
        gmail_service = build_authenticated_gmail_service(
            connection.encrypted_refresh_token
        )

        now = datetime.now(timezone.utc)

        if connection.recruitment_sync_started_at is None:
            connection.recruitment_sync_started_at = now
            db.commit()

        activation_cutoff = connection.recruitment_sync_started_at
        if activation_cutoff.tzinfo is None:
            activation_cutoff = activation_cutoff.replace(tzinfo=timezone.utc)

        # Recover at most two days, but never before activation.
        recovery_cutoff = now - timedelta(days=2)
        effective_cutoff = max(activation_cutoff, recovery_cutoff)
        # Gmail timestamps have millisecond precision; compare at the same
        # precision so a message from the activation millisecond is kept.
        effective_cutoff = effective_cutoff.replace(
            microsecond=effective_cutoff.microsecond // 1000 * 1000
        )
        after_timestamp = int(effective_cutoff.timestamp())

        messages = []
        pages_fetched = 0
        page_token = None

        while True:
            response = list_inbox_messages(
                gmail_service,
                page_token=page_token,
                max_results=500,
                after_timestamp=after_timestamp,
            )

            pages_fetched += 1
            messages.extend(response.get("messages", []))

            page_token = response.get("nextPageToken")
            if not page_token:
                break

        registered_count = 0
        duplicate_count = 0
        failed_count = 0
        skipped_before_cutoff = 0
        gmail_message_ids = []

        for message in messages:
            try:
                gmail_message_id = message["id"]

                metadata = get_message_metadata(
                    gmail_service,
                    gmail_message_id,
                )

                received_at = None

                if metadata.get("received_at"):
                    received_at = datetime.fromtimestamp(
                        int(metadata["received_at"]) / 1000,
                        tz=timezone.utc,
                    )

                    if received_at < effective_cutoff:
                        skipped_before_cutoff += 1
                        continue

                statement = (
                    pg_insert(GmailMessage)
                    .values(
                        user_id=current_user.id,
                        gmail_message_id=metadata["gmail_message_id"],
                        sender=(metadata.get("sender") or "")[:255] or None,
                        subject=(metadata.get("subject") or "")[:998] or None,
                        received_at=received_at,
                        status="pending",
                    )
                    .on_conflict_do_nothing(
                        index_elements=[
                            "user_id",
                            "gmail_message_id",
                        ]
                    )
                    .returning(GmailMessage.id)
                )

                with db.begin_nested():
                    insert_result = db.execute(statement)
                    inserted_id = insert_result.scalar_one_or_none()

                if inserted_id is not None:
                    registered_count += 1
                else:
                    duplicate_count += 1

                gmail_message_ids.append(
                    metadata["gmail_message_id"]
                )

            except Exception:
                failed_count += 1
                logging.exception(
                    "Failed to register Gmail message metadata"
                )

        db.commit()

        # Messages in the current window, plus earlier registered messages
        # that are still pending or failed (independent retry).
        message_records = db.scalars(
            select(GmailMessage)
            .where(
                GmailMessage.user_id == current_user.id,
                or_(
                    GmailMessage.gmail_message_id.in_(gmail_message_ids),
                    GmailMessage.status.in_(("pending", "failed")),
                ),
            )
            .order_by(GmailMessage.id)
        ).all()

        attachment_totals = {"attachments_found": 0, "downloaded": 0}
        resumes_processed = 0
        resume_processing_failed = 0
        matches_evaluated_total = 0
        notifications_created_total = 0
        attachment_processing_failed_messages = 0
        retried_messages = 0
        abandoned_messages = 0

        for message_record in message_records:
            if message_record.status == "processed":
                continue

            if (
                message_record.status == "failed"
                and (message_record.processing_attempts or 0)
                >= settings.gmail_message_max_attempts
            ):
                abandoned_messages += 1
                continue

            if message_record.gmail_message_id not in gmail_message_ids:
                retried_messages += 1

            try:
                message_record.processing_attempts = (
                    message_record.processing_attempts or 0
                ) + 1
                db.commit()

                result = process_gmail_inbox_message(
                    db=db,
                    gmail_service=gmail_service,
                    message_record=message_record,
                )

                attachment_totals["attachments_found"] += result.get("attachments_found", 0)
                attachment_totals["downloaded"] += result.get("attachments_downloaded", 0)
                resumes_processed += result.get("resumes_processed", 0)
                resume_processing_failed += result.get("resume_processing_failed", 0)
                matches_evaluated_total += result.get("matches_evaluated", 0)

                if result.get("notification_created"):
                    notifications_created_total += 1

                if result.get("status") == "failed":
                    attachment_processing_failed_messages += 1

            except Exception:
                db.rollback()
                attachment_processing_failed_messages += 1
                logging.exception(
                    "Failed to process Gmail message %s",
                    message_record.gmail_message_id,
                )

        try:
            recovery = run_recruitment_recovery(
                db, current_user.id, gmail_service=gmail_service
            )
        except Exception:
            db.rollback()
            logging.exception("Recruitment recovery sweep failed")
            recovery = {"errors": 1}

        try:
            retention = purge_processed_data(db, current_user.id)
        except Exception:
            db.rollback()
            logging.exception("Data retention cleanup failed")
            retention = {"errors": 1}

        stats = {
            "messages_found": len(messages),
            "new_messages_registered": registered_count,
            "retried_messages": retried_messages,
            "failed_messages": failed_count + attachment_processing_failed_messages,
            "resumes_processed": resumes_processed,
            "matches_evaluated": matches_evaluated_total,
            "recovery": recovery,
            "retention": retention,
        }
        outcome = (
            "completed_with_errors"
            if (failed_count or attachment_processing_failed_messages)
            else "completed"
        )
        _record_sync_outcome(db, connection_id, outcome, stats)

        return {
            "success": True,
            "status": outcome,
            "gmail_address": connection.gmail_address,
            "messages_found": len(messages),
            "pages_fetched": pages_fetched,
            "new_messages_registered": registered_count,
            "duplicates_skipped": duplicate_count,
            "skipped_before_cutoff": skipped_before_cutoff,
            "failed_messages": failed_count,
            "retried_messages": retried_messages,
            "abandoned_messages": abandoned_messages,
            "attachments_found": attachment_totals["attachments_found"],
            "attachments_downloaded": attachment_totals["downloaded"],
            "attachment_processing_failed_messages": (
                attachment_processing_failed_messages
            ),
            "resumes_processed": resumes_processed,
            "resume_processing_failed": resume_processing_failed,
            "matches_evaluated": matches_evaluated_total,
            "notifications_created": notifications_created_total,
            "recovery": recovery,
            "retention": retention,
            "message": "Gmail synchronization and recruitment processing completed.",
        }

    except Exception as exc:
        db.rollback()

        logging.exception("Gmail inbox synchronization failed")
        _record_sync_outcome(
            db,
            connection_id,
            "failed",
            error_message=(
                "Gmail could not be reached or authorization has expired "
                f"({type(exc).__name__}). Registered messages are kept and "
                "will be retried on the next sync."
            ),
        )

        raise HTTPException(
            status_code=502,
            detail="Gmail synchronization failed. Please check your connection and try again.",
        ) from None

@app.get("/api/v1/admin/users", tags=["Admin"])
def list_hr_users(
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List all HR accounts, including pending and inactive accounts."""

    users = db.scalars(
        select(User)
        .where(User.role == "hr")
        .order_by(User.created_at.desc())
    ).all()

    return [
        {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "is_active": user.is_active,
            "created_at": user.created_at,
        }
        for user in users
    ]


@app.patch(
    "/api/v1/admin/users/{user_id}/approve",
    tags=["Admin"],
)
def approve_hr_user(
    user_id: int,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Approve a pending HR account."""

    user = db.get(User, user_id)

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="User not found.",
        )

    if user.role != "hr":
        raise HTTPException(
            status_code=409,
            detail="Only HR accounts can be approved through this endpoint.",
        )

    if user.is_active:
        return {
            "message": "This HR account is already active.",
            "user_id": user.id,
            "is_active": user.is_active,
        }

    user.is_active = True
    db.commit()
    db.refresh(user)

    return {
        "message": "HR account approved successfully.",
        "user_id": user.id,
        "email": user.email,
        "is_active": user.is_active,
    }


@app.patch(
    "/api/v1/admin/users/{user_id}/deactivate",
    tags=["Admin"],
)
def deactivate_hr_user(
    user_id: int,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Deactivate an HR account without changing administrator accounts."""

    user = db.get(User, user_id)

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="User not found.",
        )

    if user.id == current_admin.id:
        raise HTTPException(
            status_code=409,
            detail="You cannot deactivate your own account.",
        )

    if user.role != "hr":
        raise HTTPException(
            status_code=409,
            detail="Only HR accounts can be deactivated through this endpoint.",
        )

    if not user.is_active:
        return {
            "message": "This HR account is already inactive.",
            "user_id": user.id,
            "is_active": user.is_active,
        }

    user.is_active = False
    db.commit()
    db.refresh(user)

    return {
        "message": "HR account deactivated successfully.",
        "user_id": user.id,
        "email": user.email,
        "is_active": user.is_active,
    }
