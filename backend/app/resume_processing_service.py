
import hashlib
import logging
from datetime import datetime, timezone
from email.utils import parseaddr
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    GmailAttachment,
    GmailMessage,
    RecruitmentApplicant,
    ResumeIntake,
)
from app.job_matching_service import evaluate_resume_intake_for_active_jobs
from app.resume_parser import normalize_email, parse_resume
from app.resume_storage import RESUME_STORAGE_DIR


logger = logging.getLogger(__name__)


def compute_sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def sender_email_address(sender: str | None) -> str | None:
    """Return the normalized email address from a From header."""

    if not sender:
        return None
    _, address = parseaddr(sender)
    return normalize_email(address)


def find_duplicate_intake(
    db: Session,
    user_id: int,
    content_sha256: str,
    exclude_attachment_id: int | None = None,
) -> ResumeIntake | None:
    """Find an already processed resume with identical file content."""

    query = select(ResumeIntake).where(
        ResumeIntake.user_id == user_id,
        ResumeIntake.content_sha256 == content_sha256,
        ResumeIntake.processing_status == "extracted",
    )
    if exclude_attachment_id is not None:
        query = query.where(
            ResumeIntake.gmail_attachment_id != exclude_attachment_id
        )
    return db.scalar(query.order_by(ResumeIntake.id).limit(1))


def get_or_create_applicant(
    db: Session,
    user_id: int,
    sender_email: str,
) -> RecruitmentApplicant:
    """Race-safe lookup/creation of the applicant identity for a sender."""

    applicant = db.scalar(
        select(RecruitmentApplicant).where(
            RecruitmentApplicant.user_id == user_id,
            RecruitmentApplicant.sender_email == sender_email,
        )
    )
    if applicant is not None:
        return applicant

    try:
        with db.begin_nested():
            applicant = RecruitmentApplicant(
                user_id=user_id,
                sender_email=sender_email,
            )
            db.add(applicant)
            db.flush()
        return applicant
    except IntegrityError:
        # Another worker registered the same sender concurrently.
        return db.scalar(
            select(RecruitmentApplicant).where(
                RecruitmentApplicant.user_id == user_id,
                RecruitmentApplicant.sender_email == sender_email,
            )
        )


def process_pending_resume_attachments(
    db: Session,
    message_record: GmailMessage,
    selected_attachment_ids: list[int] | None = None,
) -> dict:
    """
    Extract candidate information from downloaded resume attachments.

    - Identical resume content (SHA-256) is never processed twice for the same
      HR account, so duplicate applications cannot trigger new candidates or
      repeated ATS evaluations.
    - Each sender maps to one RecruitmentApplicant; a new, different resume
      from the same sender becomes a new resume version that updates the
      existing candidate record during matching.
    - Pending or failed attachments are retried; completed ones are skipped.
    """

    result = {
        "found": 0,
        "processed": 0,
        "failed": 0,
        "already_processed": 0,
        "duplicates": 0,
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

            content_hash = compute_sha256(file_content)

            duplicate = find_duplicate_intake(
                db,
                message_record.user_id,
                content_hash,
                exclude_attachment_id=attachment_id,
            )

            if duplicate is not None:
                attachment.processing_status = "duplicate"
                attachment.processing_error = (
                    "Identical resume content was already processed."
                )
                attachment.processed_at = datetime.now(timezone.utc)
                db.commit()
                result["duplicates"] += 1
                continue

            parsed_data = parse_resume(
                attachment.original_filename,
                file_content,
            )

            sender_email = sender_email_address(message_record.sender)
            candidate_email = parsed_data.get("email") or sender_email

            if not candidate_email:
                raise ValueError(
                    "No valid candidate email address could be determined."
                )

            applicant = None
            if sender_email:
                applicant = get_or_create_applicant(
                    db,
                    message_record.user_id,
                    sender_email,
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

            intake.applicant_id = applicant.id if applicant else None
            intake.full_name = (parsed_data.get("full_name") or "")[:150] or None
            intake.email = candidate_email
            intake.phone = parsed_data.get("phone")
            intake.skills = parsed_data.get("skills") or []
            intake.experience_years = parsed_data.get("experience_years")
            intake.education = parsed_data.get("education")
            intake.structured_data = parsed_data.get("sections") or {}
            intake.content_sha256 = content_hash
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
