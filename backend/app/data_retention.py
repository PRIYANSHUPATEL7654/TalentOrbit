"""
Data minimisation.

TalentOrbit keeps only what the recruitment workflow still needs:

* Original resume files are held temporarily (``resume_files`` table) and are
  deleted as soon as the resume is fully processed: extracted, and every ATS
  evaluation either completed or out of retries. The extracted summary
  (name, contact, skills, experience, education) and the scores remain.
* Emails that turned out not to be job applications keep only the Gmail id
  (needed so the message is never processed twice); sender, subject and the
  AI's notes about them are removed.
* Resume bytes left behind by an interrupted request are removed after a day.

``purge_processed_data`` runs at the end of every Gmail sync.
"""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, delete, exists, or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.email_models import GmailEmailClassification
from app.models import (
    GmailAttachment,
    GmailMessage,
    JobMatch,
    ResumeFile,
    ResumeIntake,
)
from app.resume_storage import delete_resume_file

logger = logging.getLogger(__name__)

TERMINAL_ATTACHMENT_STATES = ("completed", "duplicate", "ignored")
ORPHAN_FILE_AGE = timedelta(days=1)


def _evaluation_still_retryable():
    """An ATS evaluation of this attachment's resume may still need the file."""
    return exists().where(
        ResumeIntake.gmail_attachment_id == GmailAttachment.id,
        JobMatch.resume_intake_id == ResumeIntake.id,
        JobMatch.status.in_(("pending", "failed")),
        JobMatch.attempt_count < settings.job_match_max_attempts,
    )


def purge_processed_data(db: Session, user_id: int) -> dict:
    summary = {"resume_files_deleted": 0, "emails_redacted": 0, "orphans_deleted": 0}

    message_finished = or_(
        GmailMessage.status == "processed",
        and_(
            GmailMessage.status == "failed",
            GmailMessage.processing_attempts >= settings.gmail_message_max_attempts,
        ),
    )

    attachments = db.scalars(
        select(GmailAttachment)
        .join(GmailMessage, GmailMessage.id == GmailAttachment.gmail_message_id)
        .where(
            GmailMessage.user_id == user_id,
            GmailAttachment.stored_filename.is_not(None),
            message_finished,
            or_(
                GmailAttachment.processing_status.in_(TERMINAL_ATTACHMENT_STATES),
                GmailMessage.status == "failed",
            ),
            ~_evaluation_still_retryable(),
        )
    ).all()
    for attachment in attachments:
        delete_resume_file(db, attachment.stored_filename)
        attachment.stored_filename = None
        summary["resume_files_deleted"] += 1

    not_applications = db.scalars(
        select(GmailMessage)
        .join(
            GmailEmailClassification,
            GmailEmailClassification.gmail_message_record_id == GmailMessage.id,
        )
        .where(
            GmailMessage.user_id == user_id,
            GmailMessage.status == "processed",
            GmailEmailClassification.processing_status == "completed",
            GmailEmailClassification.email_category != "candidate_application",
            or_(GmailMessage.sender.is_not(None), GmailMessage.subject.is_not(None)),
        )
    ).all()
    for message in not_applications:
        message.sender = None
        message.subject = None
        classification = db.scalar(
            select(GmailEmailClassification).where(
                GmailEmailClassification.gmail_message_record_id == message.id
            )
        )
        classification.email_body = None
        classification.classification_summary = None
        classification.requested_role_hint = None
        classification.attachment_classifications = []
        summary["emails_redacted"] += 1

    referenced = select(GmailAttachment.stored_filename).where(
        GmailAttachment.stored_filename.is_not(None)
    )
    orphans = db.execute(
        delete(ResumeFile).where(
            ResumeFile.created_at < datetime.now(timezone.utc) - ORPHAN_FILE_AGE,
            ResumeFile.stored_filename.not_in(referenced),
        )
    )
    summary["orphans_deleted"] = orphans.rowcount or 0

    db.commit()
    if any(summary.values()):
        logger.info("Data retention: %s", summary)
    return summary
