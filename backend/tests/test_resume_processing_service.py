
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import (
    User,
    GmailMessage,
    GmailAttachment,
    ResumeIntake,
)
import app.resume_processing_service as resume_service


def create_test_database():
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
        firebase_uid="resume-processing-test",
        email="resume-test@example.com",
        full_name="Resume Test User",
        role="hr",
        is_active=True,
    )

    db.add(user)
    db.flush()

    message = GmailMessage(
        user_id=user.id,
        gmail_message_id="resume-test-message-001",
        sender="candidate@example.com",
        subject="AI Engineer Application",
        status="pending",
    )

    db.add(message)
    db.commit()
    db.refresh(message)

    return engine, db, message


def test_successful_resume_processing(monkeypatch, tmp_path):
    engine, db, message = create_test_database()

    try:
        resume_file = tmp_path / "resume.pdf"
        resume_file.write_bytes(b"test resume content")

        attachment = GmailAttachment(
            gmail_message_id=message.id,
            gmail_attachment_id="resume-attachment-001",
            original_filename="resume.pdf",
            mime_type="application/pdf",
            file_size=1024,
            stored_filename="resume.pdf",
            status="downloaded",
            processing_status="pending",
        )

        db.add(attachment)
        db.commit()
        db.refresh(attachment)

        monkeypatch.setattr(
            resume_service,
            "RESUME_STORAGE_DIR",
            tmp_path,
        )

        monkeypatch.setattr(
            resume_service,
            "parse_resume",
            lambda filename, content: {
                "full_name": "Test Candidate",
                "email": "candidate@example.com",
                "phone": "9876543210",
                "skills": ["Python", "FastAPI"],
                "experience_years": 2.0,
                "education": "B.Tech Computer Science",
            },
        )

        result = resume_service.process_pending_resume_attachments(
            db,
            message,
        )

        intake = db.query(ResumeIntake).filter_by(
            gmail_attachment_id=attachment.id
        ).one()

        db.refresh(attachment)

        assert result["found"] == 1
        assert result["processed"] == 1
        assert result["failed"] == 0

        assert intake.full_name == "Test Candidate"
        assert intake.email == "candidate@example.com"
        assert intake.skills == ["Python", "FastAPI"]
        assert intake.processing_status == "extracted"

        assert attachment.processing_status == "completed"

    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_missing_resume_file_marks_processing_failed(
    monkeypatch, tmp_path
):
    engine, db, message = create_test_database()

    try:
        attachment = GmailAttachment(
            gmail_message_id=message.id,
            gmail_attachment_id="missing-resume-001",
            original_filename="missing.pdf",
            mime_type="application/pdf",
            file_size=1024,
            stored_filename="missing.pdf",
            status="downloaded",
            processing_status="pending",
        )

        db.add(attachment)
        db.commit()
        db.refresh(attachment)

        monkeypatch.setattr(
            resume_service,
            "RESUME_STORAGE_DIR",
            tmp_path,
        )

        result = resume_service.process_pending_resume_attachments(
            db,
            message,
        )

        db.refresh(attachment)

        assert result["found"] == 1
        assert result["processed"] == 0
        assert result["failed"] == 1

        assert attachment.processing_status == "failed"
        assert "not found" in attachment.processing_error.lower()

        assert db.query(ResumeIntake).count() == 0

    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
