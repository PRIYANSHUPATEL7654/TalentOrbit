
import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import User, GmailMessage, GmailAttachment


@pytest.fixture
def test_db():
    """Create an isolated in-memory SQLite database."""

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

    try:
        user = User(
            firebase_uid="test-firebase-uid",
            email="attachment-test@example.com",
            full_name="Attachment Test User",
            role="hr",
            is_active=True,
        )

        db.add(user)
        db.flush()

        message = GmailMessage(
            user_id=user.id,
            gmail_message_id="test-gmail-message-001",
            sender="candidate@example.com",
            subject="Application for AI Engineer",
            status="pending",
        )

        db.add(message)
        db.commit()
        db.refresh(message)

        yield db, message

    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_attachment_database_record_creation(test_db):
    db, message = test_db

    attachment = GmailAttachment(
        gmail_message_id=message.id,
        gmail_attachment_id="test-attachment-001",
        original_filename="resume.pdf",
        mime_type="application/pdf",
        file_size=1024,
        status="pending",
    )

    db.add(attachment)
    db.commit()

    saved_attachment = (
        db.query(GmailAttachment)
        .filter_by(gmail_message_id=message.id)
        .first()
    )

    assert saved_attachment is not None
    assert saved_attachment.original_filename == "resume.pdf"
    assert saved_attachment.status == "pending"


def test_duplicate_attachment_is_rejected(test_db):
    db, message = test_db

    attachment_one = GmailAttachment(
        gmail_message_id=message.id,
        gmail_attachment_id="duplicate-attachment",
        original_filename="resume.pdf",
        mime_type="application/pdf",
        file_size=1024,
        status="pending",
    )

    db.add(attachment_one)
    db.commit()

    attachment_two = GmailAttachment(
        gmail_message_id=message.id,
        gmail_attachment_id="duplicate-attachment",
        original_filename="resume.pdf",
        mime_type="application/pdf",
        file_size=1024,
        status="pending",
    )

    db.add(attachment_two)

    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        db.commit()

    db.rollback()
