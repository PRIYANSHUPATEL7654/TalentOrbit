import logging
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.gmail_service import (
    find_resume_attachments,
    get_message_full,
    download_resume_attachment,
)
from app.models import GmailAttachment, GmailMessage
from app.resume_storage import save_resume_file



def process_gmail_message_attachments(
    db: Session,
    gmail_service,
    message_record: GmailMessage,
    selected_attachments: list[dict] | None = None,
) -> dict:
    """
    Find, download, validate and store resume attachments
    belonging to one registered Gmail message.

    Previously failed attachments can be retried.
    Successfully downloaded attachments are skipped.
    """

    if selected_attachments is None:
        gmail_message = get_message_full(
            gmail_service,
            message_record.gmail_message_id,
        )
        attachments = find_resume_attachments(gmail_message)
    else:
        attachments = selected_attachments

    result = {
        "attachments_found": len(attachments),
        "downloaded": 0,
        "duplicates_skipped": 0,
        "failed": 0,
    }

    for attachment_info in attachments:
        attachment_id = attachment_info.get("attachment_id")

        # Inline-only attachments are not tracked yet.
        if not attachment_id:
            result["duplicates_skipped"] += 1
            continue

        existing_attachment = db.scalar(
            select(GmailAttachment).where(
                GmailAttachment.gmail_message_id == message_record.id,
                GmailAttachment.gmail_attachment_id == attachment_id,
            )
        )

        # Successfully downloaded attachments must not be downloaded again.
        if existing_attachment and existing_attachment.status == "downloaded":
            result["duplicates_skipped"] += 1
            continue

        saved_file_path = None

        try:
            # Download attachment from Gmail.
            file_data = download_resume_attachment(
                gmail_service,
                message_record.gmail_message_id,
                attachment_info,
            )

            # Validate and save the file.
            saved_file = save_resume_file(
                attachment_info["filename"],
                file_data,
            )

            saved_file_path = Path(saved_file["storage_path"])

            # Update an existing failed record or create a new record.
            if existing_attachment:
                attachment_record = existing_attachment
            else:
                attachment_record = GmailAttachment(
                    gmail_message_id=message_record.id,
                    gmail_attachment_id=attachment_id,
                )
                db.add(attachment_record)

            attachment_record.original_filename = attachment_info["filename"]
            attachment_record.mime_type = saved_file["mime_type"]
            attachment_record.file_size = saved_file["size"]
            attachment_record.stored_filename = saved_file["stored_filename"]
            attachment_record.status = "downloaded"
            attachment_record.error_message = None
            attachment_record.downloaded_at = datetime.now(timezone.utc)

            db.commit()

            result["downloaded"] += 1

        except IntegrityError:
            db.rollback()

            # Remove the file if another processing attempt registered it first.
            if saved_file_path and saved_file_path.exists():
                saved_file_path.unlink()

            result["duplicates_skipped"] += 1

        except Exception as error:
            db.rollback()

            logging.exception(
                "Attachment processing failed for %s: %s",
                attachment_id,
                error,
            )

            # Remove an incomplete or unused file.
            if saved_file_path and saved_file_path.exists():
                saved_file_path.unlink()

            # Record the failure or update the existing failed record.
            try:
                failed_record = db.scalar(
                    select(GmailAttachment).where(
                        GmailAttachment.gmail_message_id == message_record.id,
                        GmailAttachment.gmail_attachment_id == attachment_id,
                    )
                )

                if failed_record is None:
                    failed_record = GmailAttachment(
                        gmail_message_id=message_record.id,
                        gmail_attachment_id=attachment_id,
                    )
                    db.add(failed_record)

                failed_record.original_filename = attachment_info["filename"]
                failed_record.mime_type = attachment_info["mime_type"]
                failed_record.file_size = attachment_info.get("size") or 0
                failed_record.status = "failed"
                failed_record.error_message = str(error)[:2000]

                db.commit()

            except Exception:
                db.rollback()

                logging.exception(
                    "Could not save failed attachment record: %s",
                    attachment_id,
                )

            result["failed"] += 1

    return result
