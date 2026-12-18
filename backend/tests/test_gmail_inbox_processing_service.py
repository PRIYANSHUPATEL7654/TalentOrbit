
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import User, GmailMessage, GmailAttachment
from app.email_models import GmailEmailClassification, HRNotification
from app.ai_schemas import EmailClassification

import app.gmail_inbox_processing_service as inbox_service


@pytest.fixture
def test_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    TestingSessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()

    user = User(
        firebase_uid="inbox-processing-test",
        email="inbox-test@example.com",
        full_name="Inbox Test User",
        role="hr",
        is_active=True,
    )

    db.add(user)
    db.flush()

    message = GmailMessage(
        user_id=user.id,
        gmail_message_id="inbox-test-message-001",
        sender="candidate@example.com",
        subject="Application for AI Engineer",
        status="pending",
    )

    db.add(message)
    db.commit()
    db.refresh(message)

    yield db, message

    db.close()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def make_classification(
    category="candidate_application",
    confidence=0.97,
    document_type="resume",
    attachment_confidence=0.98,
):
    return EmailClassification(
        email_category=category,
        confidence=confidence,
        attachments=[
            {
                "attachment_index": 0,
                "document_type": document_type,
                "confidence": attachment_confidence,
                "reason": "The document contains relevant candidate information.",
            }
        ],
        requested_role_hint="AI Engineer",
        classification_summary="Test email classification.",
    )


def prepare_candidate_email(monkeypatch, classification=None):
    attachment = {
        "filename": "resume.pdf",
        "mime_type": "application/pdf",
        "attachment_id": "inbox-resume-001",
        "size": 1024,
    }

    classification = classification or make_classification()

    monkeypatch.setattr(
        inbox_service,
        "classify_gmail_email",
        lambda **kwargs: classification,
    )
    monkeypatch.setattr(
        inbox_service,
        "get_message_full",
        lambda service, message_id: {"threadId": "thread-001"},
    )

    monkeypatch.setattr(
        inbox_service,
        "extract_email_body",
        lambda message: "I would like to apply for the AI Engineer role.",
    )

    monkeypatch.setattr(
        inbox_service,
        "find_all_attachments",
        lambda message: [attachment],
    )

    return attachment

def install_successful_processing_mocks(
    monkeypatch,
    db,
    message,
):
    def mock_download_and_store(
        database,
        gmail_service,
        message_record,
        selected_attachments=None,
    ):
        for attachment_info in selected_attachments or []:
            database.add(
                GmailAttachment(
                    gmail_message_id=message_record.id,
                    gmail_attachment_id=attachment_info["attachment_id"],
                    original_filename=attachment_info["filename"],
                    mime_type=attachment_info["mime_type"],
                    file_size=attachment_info["size"],
                    stored_filename="stored-resume.pdf",
                    status="downloaded",
                    processing_status="pending",
                )
            )

        database.commit()

        return {
            "attachments_found": len(selected_attachments or []),
            "downloaded": len(selected_attachments or []),
            "duplicates_skipped": 0,
            "failed": 0,
        }

    monkeypatch.setattr(
        inbox_service,
        "process_gmail_message_attachments",
        mock_download_and_store,
    )

    monkeypatch.setattr(
        inbox_service,
        "process_pending_resume_attachments",
        lambda database, message_record, selected_attachment_ids=None: {
            "found": 1,
            "processed": 1,
            "failed": 0,
            "matching_jobs_found": 1,
            "matches_evaluated": 1,
            "matching_failed": 0,
        },
    )


def test_candidate_email_with_valid_resume_is_processed(
    test_db,
    monkeypatch,
    tmp_path,
):
    db, message = test_db

    monkeypatch.setattr(
        inbox_service,
        "RESUME_STORAGE_DIR",
        str(tmp_path),
    )

    (tmp_path / "stored-resume.pdf").write_bytes(b"test resume content")

    monkeypatch.setattr(
        inbox_service,
        "extract_text",
        lambda filename, content: "John Doe john@example.com Education Skills Projects Experience",
    )

    prepare_candidate_email(monkeypatch)
    install_successful_processing_mocks(monkeypatch, db, message)

    result = inbox_service.process_gmail_inbox_message(
        db,
        object(),
        message,
    )

    classification = db.query(GmailEmailClassification).filter_by(
        gmail_message_record_id=message.id
    ).one()

    attachment = db.query(GmailAttachment).filter_by(
        gmail_message_id=message.id
    ).one()

    db.refresh(message)

    assert result["status"] == "processed"
    assert result["email_category"] == "candidate_application"
    assert result["attachments_downloaded"] == 1
    assert result["resumes_processed"] == 1
    assert result["matches_evaluated"] == 1

    assert classification.processing_status == "completed"
    assert classification.review_status == "not_required"
    assert classification.thread_id == "thread-001"
    # Email bodies are never persisted (data minimization).
    assert classification.email_body is None

    assert attachment.status == "downloaded"
    assert message.status == "processed"

    assert db.query(HRNotification).count() == 0



def test_non_candidate_email_is_ignored_without_hr_review(
    test_db,
    monkeypatch,
):
    db, message = test_db

    prepare_candidate_email(monkeypatch)

    monkeypatch.setattr(
        inbox_service,
        "find_all_attachments",
        lambda message: [
            {
                "filename": "company-logo.png",
                "mime_type": "image/png",
                "attachment_id": "image-001",
                "size": 512,
            }
        ],
    )

    result = inbox_service.process_gmail_inbox_message(
        db,
        object(),
        message,
    )

    classification = db.query(GmailEmailClassification).filter_by(
        gmail_message_record_id=message.id
    ).one()

    db.refresh(message)

    assert result["status"] == "processed"
    assert result["email_category"] == "uncertain"
    assert classification.processing_status == "completed"
    assert classification.review_status == "not_required"
    assert message.status == "processed"
    assert db.query(GmailAttachment).count() == 0
    assert db.query(HRNotification).count() == 0

def test_candidate_email_without_resume_is_ignored(
    test_db,
    monkeypatch,
):
    db, message = test_db

    monkeypatch.setattr(
        inbox_service,
        "get_message_full",
        lambda service, message_id: {"threadId": "thread-no-resume"},
    )

    monkeypatch.setattr(
        inbox_service,
        "extract_email_body",
        lambda message: "I would like to apply for the AI Engineer role.",
    )

    monkeypatch.setattr(
        inbox_service,
        "find_all_attachments",
        lambda message: [],
    )

    result = inbox_service.process_gmail_inbox_message(
        db,
        object(),
        message,
    )

    classification = db.query(GmailEmailClassification).filter_by(
        gmail_message_record_id=message.id
    ).one()

    db.refresh(message)

    assert result["status"] == "processed"
    assert result["email_category"] == "uncertain"
    assert result["resumes_processed"] == 0
    assert classification.processing_status == "completed"
    assert classification.review_status == "not_required"
    assert classification.thread_id == "thread-no-resume"
    assert db.query(GmailAttachment).count() == 0
    assert db.query(HRNotification).count() == 0
    assert message.status == "processed"

def test_unsupported_attachment_is_ignored(
    test_db,
    monkeypatch,
):
    db, message = test_db

    prepare_candidate_email(monkeypatch)

    monkeypatch.setattr(
        inbox_service,
        "find_all_attachments",
        lambda message: [
            {
                "filename": "brochure.exe",
                "mime_type": "application/octet-stream",
                "attachment_id": "unsupported-001",
                "size": 1024,
            }
        ],
    )

    result = inbox_service.process_gmail_inbox_message(
        db,
        object(),
        message,
    )

    classification = db.query(GmailEmailClassification).filter_by(
        gmail_message_record_id=message.id
    ).one()

    db.refresh(message)

    assert result["status"] == "processed"
    assert result["email_category"] == "uncertain"
    assert result["resumes_processed"] == 0
    assert classification.processing_status == "completed"
    assert classification.review_status == "not_required"
    assert db.query(GmailAttachment).count() == 0
    assert db.query(HRNotification).count() == 0
    assert message.status == "processed"

def test_completed_email_is_not_processed_again(
    test_db,
    monkeypatch,
):
    db, message = test_db

    existing = GmailEmailClassification(
        user_id=message.user_id,
        gmail_message_record_id=message.id,
        email_category="candidate_application",
        confidence=0.98,
        processing_status="completed",
        review_status="not_required",
    )

    db.add(existing)
    db.commit()

    def unexpected_call(*args, **kwargs):
        pytest.fail(
            "Already classified email should not be downloaded or classified again."
        )

    monkeypatch.setattr(
        inbox_service,
        "get_message_full",
        unexpected_call,
    )

    result = inbox_service.process_gmail_inbox_message(
        db,
        object(),
        message,
    )

    assert result["status"] == "already_classified"
    assert result["email_category"] == "candidate_application"

    assert db.query(GmailEmailClassification).count() == 1
    assert db.query(HRNotification).count() == 0
