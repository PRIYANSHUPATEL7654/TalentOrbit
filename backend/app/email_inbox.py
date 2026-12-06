
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_hr
from app.email_models import GmailEmailClassification, HRNotification
from app.models import GmailAttachment, GmailMessage, User


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/gmail",
    tags=["Gmail Inbox"],
)


@router.get("/inbox")
def list_gmail_inbox(
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    review_status: str | None = Query(default=None),
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    """
    List all synchronized Gmail messages belonging to this HR user.

    Messages without an AI classification are included.
    This endpoint only reads TalentOrbit's database.
    """

    if review_status not in {None, "pending", "reviewed", "not_required"}:
        raise HTTPException(
            status_code=422,
            detail="Invalid review_status filter.",
        )

    statement = (
        select(GmailMessage, GmailEmailClassification)
        .outerjoin(
            GmailEmailClassification,
            GmailEmailClassification.gmail_message_record_id
            == GmailMessage.id,
        )
        .where(GmailMessage.user_id == current_user.id)
    )

    if review_status is not None:
        statement = statement.where(
            GmailEmailClassification.review_status == review_status
        )

    total = db.scalar(
        select(func.count())
        .select_from(GmailMessage)
        .outerjoin(
            GmailEmailClassification,
            GmailEmailClassification.gmail_message_record_id
            == GmailMessage.id,
        )
        .where(GmailMessage.user_id == current_user.id)
        .where(
            True
            if review_status is None
            else GmailEmailClassification.review_status == review_status
        )
    ) or 0

    results = db.execute(
        statement
        .order_by(
            GmailMessage.received_at.desc().nullslast(),
            GmailMessage.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    ).all()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "emails": [
            {
                "id": message.id,
                "gmail_message_id": message.gmail_message_id,
                "sender": message.sender,
                "subject": message.subject,
                "received_at": message.received_at,
                "status": message.status,
                "error_message": message.error_message,
                "processed_at": message.processed_at,
                "email_category": (
                    classification.email_category
                    if classification
                    else None
                ),
                "confidence": (
                    classification.confidence
                    if classification
                    else None
                ),
                "processing_status": (
                    classification.processing_status
                    if classification
                    else "pending"
                ),
                "review_status": (
                    classification.review_status
                    if classification
                    else "not_classified"
                ),
                "classification_summary": (
                    classification.classification_summary
                    if classification
                    else None
                ),
            }
            for message, classification in results
        ],
    }


@router.get("/inbox/{message_record_id}")
def get_gmail_inbox_message(
    message_record_id: int,
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    """
    Retrieve one email's stored body, classification and attachment details.
    """

    result = db.execute(
        select(GmailMessage, GmailEmailClassification)
        .outerjoin(
            GmailEmailClassification,
            GmailEmailClassification.gmail_message_record_id
            == GmailMessage.id,
        )
        .where(
            GmailMessage.id == message_record_id,
            GmailMessage.user_id == current_user.id,
        )
    ).first()

    if result is None:
        raise HTTPException(
            status_code=404,
            detail="Email not found.",
        )

    message, classification = result

    attachments = db.scalars(
        select(GmailAttachment)
        .where(GmailAttachment.gmail_message_id == message.id)
        .order_by(GmailAttachment.id.asc())
    ).all()

    return {
        "email": {
            "id": message.id,
            "gmail_message_id": message.gmail_message_id,
            "sender": message.sender,
            "subject": message.subject,
            "received_at": message.received_at,
            "status": message.status,
            "error_message": message.error_message,
            "processed_at": message.processed_at,
        },
        "classification": (
            {
                "email_category": classification.email_category,
                "confidence": classification.confidence,
                "processing_status": classification.processing_status,
                "review_status": classification.review_status,
                "requested_role_hint": classification.requested_role_hint,
                "classification_summary": (
                    classification.classification_summary
                ),
                "attachment_classifications": (
                    classification.attachment_classifications or []
                ),
                "error_message": classification.error_message,
                "created_at": classification.created_at,
                "updated_at": classification.updated_at,
            }
            if classification
            else None
        ),
        "email_body": (
            classification.email_body
            if classification
            else None
        ),
        "attachments": [
            {
                "id": attachment.id,
                "filename": attachment.original_filename,
                "mime_type": attachment.mime_type,
                "file_size": attachment.file_size,
                "status": attachment.status,
                "processing_status": attachment.processing_status,
                "processing_error": attachment.processing_error,
                "error_message": attachment.error_message,
                "downloaded_at": attachment.downloaded_at,
            }
            for attachment in attachments
        ],
    }


@router.get("/notifications")
def list_hr_notifications(
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    unread_only: bool = False,
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    """List notifications belonging only to the authenticated HR user."""

    statement = select(HRNotification).where(
        HRNotification.user_id == current_user.id
    )

    if unread_only:
        statement = statement.where(HRNotification.is_read.is_(False))

    total = db.scalar(
        select(func.count())
        .select_from(HRNotification)
        .where(HRNotification.user_id == current_user.id)
        .where(
            True
            if not unread_only
            else HRNotification.is_read.is_(False)
        )
    ) or 0

    notifications = db.scalars(
        statement
        .order_by(
            HRNotification.created_at.desc(),
            HRNotification.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    ).all()

    unread_count = db.scalar(
        select(func.count())
        .select_from(HRNotification)
        .where(
            HRNotification.user_id == current_user.id,
            HRNotification.is_read.is_(False),
        )
    ) or 0

    return {
        "total": total,
        "unread_count": unread_count,
        "limit": limit,
        "offset": offset,
        "notifications": [
            {
                "id": notification.id,
                "gmail_message_record_id": (
                    notification.gmail_message_record_id
                ),
                "notification_type": notification.notification_type,
                "title": notification.title,
                "message": notification.message,
                "is_read": notification.is_read,
                "created_at": notification.created_at,
            }
            for notification in notifications
        ],
    }


@router.post("/notifications/{notification_id}/read")
def mark_notification_read(
    notification_id: int,
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    """Mark a TalentOrbit notification as read, without modifying Gmail."""

    notification = db.scalar(
        select(HRNotification).where(
            HRNotification.id == notification_id,
            HRNotification.user_id == current_user.id,
        )
    )

    if notification is None:
        raise HTTPException(
            status_code=404,
            detail="Notification not found.",
        )

    notification.is_read = True
    db.commit()

    return {
        "message": "Notification marked as read.",
        "notification_id": notification.id,
        "is_read": notification.is_read,
    }


@router.post("/inbox/{message_record_id}/review")
def mark_email_reviewed(
    message_record_id: int,
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    """
    Mark an email as reviewed in TalentOrbit.

    This does not change Gmail's read/unread state or any other Gmail data.
    """

    message = db.scalar(
        select(GmailMessage).where(
            GmailMessage.id == message_record_id,
            GmailMessage.user_id == current_user.id,
        )
    )

    if message is None:
        raise HTTPException(
            status_code=404,
            detail="Email not found.",
        )

    classification = db.scalar(
        select(GmailEmailClassification).where(
            GmailEmailClassification.gmail_message_record_id
            == message.id,
            GmailEmailClassification.user_id == current_user.id,
        )
    )

    if classification is None:
        raise HTTPException(
            status_code=409,
            detail="This email has not been classified yet.",
        )

    classification.review_status = "reviewed"

    db.commit()

    return {
        "message": "Email marked as reviewed in TalentOrbit.",
        "email_id": message.id,
        "review_status": classification.review_status,
        "gmail_modified": False,
    }
