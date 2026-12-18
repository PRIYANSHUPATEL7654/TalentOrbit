
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import User, GmailMessage, GmailAttachment
import app.gmail_attachment_service as attachment_service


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
        firebase_uid="attachment-service-test",
        email="service-test@example.com",
        full_name="Service Test User",
        role="hr",
        is_active=True,
    )

    db.add(user)
    db.flush()

    message = GmailMessage(
        user_id=user.id,
        gmail_message_id="gmail-test-message-001",
        sender="candidate@example.com",
        subject="AI Engineer Application",
        status="pending",
    )

    db.add(message)
    db.commit()
    db.refresh(message)

    yield db, message

    db.close()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_successful_attachment_download_and_storage(
    test_db, monkeypatch, tmp_path
):
    db, message = test_db

    monkeypatch.setattr(
        attachment_service,
        "get_message_full",
        lambda service, message_id: {"payload": {}},
    )

    monkeypatch.setattr(
        attachment_service,
        "find_resume_attachments",
        lambda gmail_message: [
            {
                "filename": "resume.pdf",
                "mime_type": "application/pdf",
                "attachment_id": "attachment-001",
                "size": 1024,
            }
        ],
    )

    monkeypatch.setattr(
        attachment_service,
        "download_resume_attachment",
        lambda service, message_id, attachment: b"fake-pdf-data",
    )

    monkeypatch.setattr(
        attachment_service,
        "save_resume_file",
        lambda db, filename, data: {
            "mime_type": "application/pdf",
            "size": len(data),
            "stored_filename": "unique-resume.pdf",
            "storage_path": str(tmp_path / "unique-resume.pdf"),
        },
    )

    result = attachment_service.process_gmail_message_attachments(
        db, object(), message
    )

    saved = db.query(GmailAttachment).filter_by(
        gmail_message_id=message.id
    ).one()

    assert result["attachments_found"] == 1
    assert result["downloaded"] == 1
    assert result["failed"] == 0
    assert saved.original_filename == "resume.pdf"
    assert saved.status == "downloaded"
    assert saved.stored_filename == "unique-resume.pdf"


def test_existing_attachment_is_skipped(test_db, monkeypatch):
    db, message = test_db

    existing = GmailAttachment(
        gmail_message_id=message.id,
        gmail_attachment_id="attachment-duplicate",
        original_filename="resume.pdf",
        mime_type="application/pdf",
        file_size=1024,
        status="downloaded",
    )

    db.add(existing)
    db.commit()

    monkeypatch.setattr(
        attachment_service,
        "get_message_full",
        lambda service, message_id: {"payload": {}},
    )

    monkeypatch.setattr(
        attachment_service,
        "find_resume_attachments",
        lambda gmail_message: [
            {
                "filename": "resume.pdf",
                "mime_type": "application/pdf",
                "attachment_id": "attachment-duplicate",
                "size": 1024,
            }
        ],
    )

    def unexpected_download(*args, **kwargs):
        pytest.fail("Existing attachment should not be downloaded again.")

    monkeypatch.setattr(
        attachment_service,
        "download_resume_attachment",
        unexpected_download,
    )

    result = attachment_service.process_gmail_message_attachments(
        db, object(), message
    )

    assert result["duplicates_skipped"] == 1
    assert result["downloaded"] == 0


def test_failed_download_is_recorded(test_db, monkeypatch):
    db, message = test_db

    monkeypatch.setattr(
        attachment_service,
        "get_message_full",
        lambda service, message_id: {"payload": {}},
    )

    monkeypatch.setattr(
        attachment_service,
        "find_resume_attachments",
        lambda gmail_message: [
            {
                "filename": "resume.pdf",
                "mime_type": "application/pdf",
                "attachment_id": "attachment-failed",
                "size": 1024,
            }
        ],
    )

    def fail_download(*args, **kwargs):
        raise ValueError("Simulated Gmail download failure")

    monkeypatch.setattr(
        attachment_service,
        "download_resume_attachment",
        fail_download,
    )

    result = attachment_service.process_gmail_message_attachments(
        db, object(), message
    )

    failed = db.query(GmailAttachment).filter_by(
        gmail_message_id=message.id
    ).one()

    assert result["failed"] == 1
    assert result["downloaded"] == 0
    assert failed.status == "failed"
    assert "Simulated Gmail download failure" in failed.error_message


def test_failed_attachment_can_be_retried_successfully(
    test_db, monkeypatch, tmp_path
):
    db, message = test_db

    monkeypatch.setattr(
        attachment_service,
        "get_message_full",
        lambda service, message_id: {"payload": {}},
    )

    monkeypatch.setattr(
        attachment_service,
        "find_resume_attachments",
        lambda gmail_message: [
            {
                "filename": "resume.pdf",
                "mime_type": "application/pdf",
                "attachment_id": "attachment-retry-001",
                "size": 1024,
            }
        ],
    )

    download_attempts = {"count": 0}

    def mock_download(service, message_id, attachment):
        download_attempts["count"] += 1

        if download_attempts["count"] == 1:
            raise ValueError("Temporary download failure")

        return b"valid-test-file-data"

    monkeypatch.setattr(
        attachment_service,
        "download_resume_attachment",
        mock_download,
    )

    monkeypatch.setattr(
        attachment_service,
        "save_resume_file",
        lambda db, filename, data: {
            "mime_type": "application/pdf",
            "size": len(data),
            "stored_filename": "retried-resume.pdf",
            "storage_path": str(tmp_path / "retried-resume.pdf"),
        },
    )

    # First attempt should fail and create a failed record.
    first_result = attachment_service.process_gmail_message_attachments(
        db, object(), message
    )

    failed_record = db.query(GmailAttachment).filter_by(
        gmail_message_id=message.id,
        gmail_attachment_id="attachment-retry-001",
    ).one()

    assert first_result["failed"] == 1
    assert failed_record.status == "failed"

    # Second attempt should retry and update the same record.
    second_result = attachment_service.process_gmail_message_attachments(
        db, object(), message
    )

    updated_record = db.query(GmailAttachment).filter_by(
        gmail_message_id=message.id,
        gmail_attachment_id="attachment-retry-001",
    ).one()

    assert second_result["downloaded"] == 1
    assert updated_record.status == "downloaded"
    assert updated_record.error_message is None
    assert updated_record.stored_filename == "retried-resume.pdf"

    # Confirm only one database record exists.
    assert db.query(GmailAttachment).filter_by(
        gmail_message_id=message.id,
        gmail_attachment_id="attachment-retry-001",
    ).count() == 1
