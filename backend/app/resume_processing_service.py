
import logging
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import GmailAttachment, GmailMessage, ResumeIntake
from app.job_matching_service import evaluate_resume_intake_for_active_jobs
from app.resume_parser import parse_resume
from app.resume_storage import RESUME_STORAGE_DIR


logger = logging.getLogger(__name__)


def process_pending_resume_attachments(
    db: Session,
    message_record: GmailMessage,
    selected_attachment_ids: list[int] | None = None,
) -> dict:
    """
    Extract candidate information from downloaded resume attachments.

    Processes both newly downloaded and previously downloaded attachments
    whose processing status is pending or failed.
    """

    result = {
        "found": 0,
        "processed": 0,
        "failed": 0,
        "already_processed": 0,
        "matches_evaluated": 0,
        "matching_failed": 0,
    }

    attachment_filters = [
        GmailAttachment.gmail_message_id == message_record.id,
        GmailAttachment.status == "downloaded",
        GmailAttachment.processing_status.in_(["pending", "failed"]),
        GmailAttachment.stored_filename.is_not(None),
    ]

    if selected_attachment_ids is not None:
        attachment_filters.append(
            GmailAttachment.id.in_(selected_attachment_ids)
        )

    attachments = db.scalars(
        select(GmailAttachment).where(*attachment_filters)
    ).all()

    result["found"] = len(attachments)

    for attachment in attachments:
        attachment_id = attachment.id

        try:
            file_path = (
                Path(RESUME_STORAGE_DIR) / attachment.stored_filename
            )

            if not file_path.is_file():
                raise FileNotFoundError(
                    f"Stored resume file not found: {attachment.stored_filename}"
                )

            file_content = file_path.read_bytes()

            if not file_content:
                raise ValueError("The stored resume file is empty.")

            parsed_data = parse_resume(
                attachment.original_filename,
                file_content,
            )

            existing_intake = db.scalar(
                select(ResumeIntake).where(
                    ResumeIntake.gmail_attachment_id == attachment_id
                )
            )

            if existing_intake is None:
                intake = ResumeIntake(
                    gmail_attachment_id=attachment_id,
                    user_id=message_record.user_id,
                )
                db.add(intake)
            else:
                intake = existing_intake
                result["already_processed"] += 1

            # Save the extracted candidate information.
            intake.full_name = parsed_data.get("full_name")
            intake.email = parsed_data.get("email")
            intake.phone = parsed_data.get("phone")
            intake.skills = parsed_data.get("skills") or []
            intake.experience_years = parsed_data.get(
                "experience_years"
            )
            intake.education = parsed_data.get("education")

            # AI-based role identification will be added separately.
            intake.requested_role = None

            intake.processing_status = "extracted"
            intake.processing_error = None
            intake.updated_at = datetime.now(timezone.utc)

            attachment.processing_status = "completed"
            attachment.processing_error = None
            attachment.processed_at = datetime.now(timezone.utc)

            db.commit()
            result["processed"] += 1

            # Matching runs only after extraction has been committed.
            try:
                match_result = evaluate_resume_intake_for_active_jobs(
                    db,
                    intake.id,
                    message_record.user_id,
                )
                result["matches_evaluated"] += match_result.get(
                    "evaluated", 0
                )
                result["matching_failed"] += match_result.get(
                    "failed", 0
                )
            except Exception:
                db.rollback()
                result["matching_failed"] += 1
                logger.exception(
                    "Job matching failed for extracted resume intake %s",
                    intake.id,
                )

        except Exception as exc:
            db.rollback()

            logger.exception(
                "Resume processing failed for attachment %s",
                attachment_id,
            )

            # Re-fetch after rollback before updating failure status.
            failed_attachment = db.get(
                GmailAttachment,
                attachment_id,
            )

            if failed_attachment is not None:
                failed_attachment.processing_status = "failed"
                failed_attachment.processing_error = str(exc)[:2000]
                failed_attachment.processed_at = datetime.now(
                    timezone.utc
                )

                intake = db.scalar(
                    select(ResumeIntake).where(
                        ResumeIntake.gmail_attachment_id == attachment_id
                    )
                )

                if intake is not None:
                    intake.processing_status = "failed"
                    intake.processing_error = str(exc)[:2000]

                try:
                    db.commit()
                except Exception:
                    db.rollback()
                    logger.exception(
                        "Could not save resume processing failure status "
                        "for attachment %s",
                        attachment_id,
                    )

            result["failed"] += 1

    return result
