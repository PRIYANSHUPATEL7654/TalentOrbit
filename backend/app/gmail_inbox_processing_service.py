
import logging
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_email_classification_service import (
    classify_gmail_email,
    get_automatic_resume_attachment_indexes,
)
from app.email_models import GmailEmailClassification
from app.gmail_attachment_service import process_gmail_message_attachments
from app.gmail_service import (
    extract_email_body,
    find_all_attachments,
    get_message_full,
)
from app.models import GmailAttachment, GmailMessage
from app.resume_parser import extract_text
from app.resume_processing_service import (
    compute_sha256,
    find_duplicate_intake,
    process_pending_resume_attachments,
)
from app.resume_storage import RESUME_STORAGE_DIR


logger = logging.getLogger(__name__)


def process_gmail_inbox_message(
    db: Session,
    gmail_service,
    message_record: GmailMessage,
) -> dict:
    """
    Process one Gmail message through the autonomous recruitment pipeline.

    Processing rules:
    - Only PDF/DOCX attachments are considered.
    - Gemini must classify the email as a candidate application.
    - Gemini must classify individual attachments as resumes.
    - Both email and attachment confidence must meet the automatic
      processing threshold.
    - Only approved attachments enter resume processing.
    - Failed messages remain retryable during subsequent syncs.

    Gmail inbox operations remain read-only.
    """

    result = {
        "status": "skipped",
        "email_category": None,
        "attachments_found": 0,
        "attachments_downloaded": 0,
        "resumes_processed": 0,
        "resume_processing_failed": 0,
        "matches_evaluated": 0,
        "notification_created": False,
    }

    existing_classification = db.scalar(
        select(GmailEmailClassification).where(
            GmailEmailClassification.gmail_message_record_id
            == message_record.id
        )
    )

    # Completed messages are not processed again.
    if (
        existing_classification is not None
        and existing_classification.processing_status == "completed"
    ):
        result["status"] = "already_classified"
        result["email_category"] = (
            existing_classification.email_category
        )
        return result

    try:
        gmail_message = get_message_full(
            gmail_service,
            message_record.gmail_message_id,
        )

        email_body = extract_email_body(gmail_message)
        attachments = find_all_attachments(gmail_message)

        result["attachments_found"] = len(attachments)

        # Only supported document formats can enter classification.
        supported_attachments = [
            attachment
            for attachment in attachments
            if (attachment.get("filename") or "").lower().endswith(
                (".pdf", ".docx")
            )
        ]

        result["email_category"] = "uncertain"

        if existing_classification is None:
            classification_record = GmailEmailClassification(
                user_id=message_record.user_id,
                gmail_message_record_id=message_record.id,
            )
            db.add(classification_record)
        else:
            classification_record = existing_classification

        classification_record.thread_id = gmail_message.get("threadId")
        # Email bodies are used transiently for classification only and are
        # never stored or shown to HR (data minimization).
        classification_record.email_body = None
        classification_record.email_category = "uncertain"
        classification_record.confidence = None
        classification_record.requested_role_hint = None
        classification_record.attachment_classifications = []
        classification_record.classification_summary = (
            "Waiting for automatic email and document classification."
        )
        classification_record.review_status = "not_required"

        db.commit()
        db.refresh(classification_record)

        # No supported documents means no candidate application.
        if not supported_attachments:
            classification_record.processing_status = "completed"
            classification_record.classification_summary = (
                "No supported PDF/DOCX attachments were found. "
                "No candidate application was created."
            )
            classification_record.error_message = None

            message_record.status = "processed"
            message_record.processed_at = datetime.now(timezone.utc)

            db.commit()

            result["status"] = "processed"
            return result

        # Every supported attachment must have a trackable Gmail ID.
        selected_attachments = [
            attachment
            for attachment in supported_attachments
            if attachment.get("attachment_id")
        ]

        if len(selected_attachments) != len(supported_attachments):
            raise ValueError(
                "One or more PDF/DOCX attachments do not have "
                "a trackable Gmail attachment ID."
            )

        # Download and store the supported attachments.
        attachment_result = process_gmail_message_attachments(
            db,
            gmail_service,
            message_record,
            selected_attachments=selected_attachments,
        )

        result["attachments_downloaded"] = (
            attachment_result["downloaded"]
        )

        selected_gmail_attachment_ids = [
            attachment["attachment_id"]
            for attachment in selected_attachments
        ]

        downloaded_records = db.scalars(
            select(GmailAttachment).where(
                GmailAttachment.gmail_message_id == message_record.id,
                GmailAttachment.gmail_attachment_id.in_(
                    selected_gmail_attachment_ids
                ),
                GmailAttachment.status == "downloaded",
            )
        ).all()

        # Restore the original Gmail attachment order.
        downloaded_by_gmail_id = {
            attachment.gmail_attachment_id: attachment
            for attachment in downloaded_records
        }

        if len(downloaded_by_gmail_id) != len(selected_attachments):
            raise RuntimeError(
                "Not all supported attachments were successfully stored."
            )

        # Identical resumes that were already processed (for example a
        # follow-up email re-attaching the same CV) are ignored without any
        # AI usage and never create a new application.
        new_selected_attachments = []
        for attachment_info in selected_attachments:
            stored_attachment = downloaded_by_gmail_id[
                attachment_info["attachment_id"]
            ]
            file_path = (
                Path(RESUME_STORAGE_DIR)
                / (stored_attachment.stored_filename or "")
            )
            duplicate = None
            if stored_attachment.stored_filename and file_path.is_file():
                duplicate = find_duplicate_intake(
                    db,
                    message_record.user_id,
                    compute_sha256(file_path.read_bytes()),
                    exclude_attachment_id=stored_attachment.id,
                )
            if duplicate is not None:
                stored_attachment.processing_status = "duplicate"
                stored_attachment.processing_error = (
                    "Identical resume content was already processed."
                )
                stored_attachment.processed_at = datetime.now(timezone.utc)
            else:
                new_selected_attachments.append(attachment_info)

        if not new_selected_attachments:
            classification_record.processing_status = "completed"
            classification_record.email_category = "candidate_application"
            classification_record.classification_summary = (
                "Every attached resume was already received. The message was "
                "treated as a follow-up and no new application was created."
            )
            classification_record.error_message = None
            message_record.status = "processed"
            message_record.processed_at = datetime.now(timezone.utc)
            db.commit()
            result["status"] = "processed"
            result["email_category"] = "duplicate_resume"
            return result

        db.commit()
        selected_attachments = new_selected_attachments

        # Extract actual document text before asking Gemini to classify.
        classifier_attachments = []

        for attachment_info in selected_attachments:
            gmail_attachment_id = attachment_info["attachment_id"]

            stored_attachment = downloaded_by_gmail_id[
                gmail_attachment_id
            ]

            if not stored_attachment.stored_filename:
                raise RuntimeError(
                    "A downloaded attachment has no stored filename."
                )

            file_path = (
                Path(RESUME_STORAGE_DIR)
                / stored_attachment.stored_filename
            )

            if not file_path.is_file():
                raise FileNotFoundError(
                    "A stored Gmail attachment file could not be found."
                )

            document_text = extract_text(
                stored_attachment.original_filename,
                file_path.read_bytes(),
            )

            classifier_attachments.append(
                {
                    "filename": stored_attachment.original_filename,
                    "text": document_text,
                }
            )

        # Classify the email and every supported attachment.
        classification = classify_gmail_email(
            sender=message_record.sender,
            subject=message_record.subject,
            email_body=email_body,
            attachments=classifier_attachments,
        )

        automatic_indexes = (
            get_automatic_resume_attachment_indexes(classification)
        )

        result["email_category"] = classification.email_category

        # Persist the classification result.
        classification_record.email_category = (
            classification.email_category
        )
        classification_record.confidence = classification.confidence
        classification_record.requested_role_hint = (
            classification.requested_role_hint
        )
        classification_record.classification_summary = (
            classification.classification_summary
        )
        classification_record.attachment_classifications = [
            {
                "attachment_index": item.attachment_index,
                "filename": selected_attachments[
                    item.attachment_index
                ]["filename"],
                "document_type": item.document_type,
                "confidence": item.confidence,
                "reason": item.reason,
            }
            for item in classification.attachments
        ]

        approved_gmail_attachment_ids = {
            selected_attachments[index]["attachment_id"]
            for index in automatic_indexes
        }

        # Permanently exclude attachments not approved for resume intake.
        for attachment_info in selected_attachments:
            gmail_attachment_id = attachment_info["attachment_id"]

            if gmail_attachment_id in approved_gmail_attachment_ids:
                continue

            stored_attachment = downloaded_by_gmail_id[
                gmail_attachment_id
            ]

            stored_attachment.processing_status = "ignored"
            stored_attachment.processing_error = (
                "The email or attachment did not meet the automatic "
                "candidate-resume classification requirements."
            )
            stored_attachment.processed_at = datetime.now(timezone.utc)

        db.commit()

        # Do not create applicants or resume intakes without an approved
        # candidate email and at least one approved resume attachment.
        if not automatic_indexes:
            classification_record.processing_status = "completed"
            classification_record.error_message = None

            message_record.status = "processed"
            message_record.processed_at = datetime.now(timezone.utc)

            db.commit()

            result["status"] = "processed"
            return result

        # Convert approved classifier indexes to database attachment IDs.
        selected_database_ids = [
            downloaded_by_gmail_id[
                selected_attachments[index]["attachment_id"]
            ].id
            for index in automatic_indexes
        ]

        # Only approved attachments enter resume extraction and matching.
        resume_result = process_pending_resume_attachments(
            db,
            message_record,
            selected_attachment_ids=selected_database_ids,
        )

        result["resumes_processed"] = resume_result["processed"]
        result["resume_processing_failed"] = resume_result["failed"]
        result["matches_evaluated"] = resume_result["matches_evaluated"]

        # Check whether any part of the pipeline failed.
        processing_problems = []

        if attachment_result["failed"]:
            processing_problems.append(
                f"{attachment_result['failed']} attachment(s) "
                "could not be downloaded or validated."
            )

        if len(downloaded_by_gmail_id) < len(selected_attachments):
            processing_problems.append(
                "Not all supported attachments were successfully stored."
            )

        if resume_result["failed"]:
            processing_problems.append(
                f"{resume_result['failed']} resume(s) "
                "could not be extracted."
            )

        if resume_result["matching_failed"]:
            processing_problems.append(
                "AI job matching failed for one or more resumes."
            )

        if processing_problems:
            raise RuntimeError(" ".join(processing_problems))

        classification_record.processing_status = "completed"
        classification_record.review_status = "not_required"
        classification_record.error_message = None

        message_record.status = "processed"
        message_record.processed_at = datetime.now(timezone.utc)

        db.commit()

        result["status"] = "processed"
        return result

    except Exception as exc:
        db.rollback()

        logger.exception(
            "Gmail inbox message processing failed for %s",
            message_record.gmail_message_id,
        )

        try:
            classification_record = db.scalar(
                select(GmailEmailClassification).where(
                    GmailEmailClassification.gmail_message_record_id
                    == message_record.id
                )
            )

            if classification_record is None:
                classification_record = GmailEmailClassification(
                    user_id=message_record.user_id,
                    gmail_message_record_id=message_record.id,
                )
                db.add(classification_record)

            classification_record.processing_status = "failed"
            classification_record.review_status = "not_required"
            classification_record.error_message = str(exc)[:2000]
            classification_record.classification_summary = (
                "Automatic email or resume processing failed. "
                "The message can be retried during a subsequent sync."
            )

            if not classification_record.email_category:
                classification_record.email_category = "uncertain"

            message_record.status = "failed"

            db.commit()

        except Exception:
            db.rollback()

            logger.exception(
                "Could not persist Gmail processing failure for %s",
                message_record.gmail_message_id,
            )

        result["status"] = "failed"
        return result
