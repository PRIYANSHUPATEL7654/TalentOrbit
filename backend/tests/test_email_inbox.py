
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import dependencies
from app.database import Base, get_db
from app.email_models import GmailEmailClassification, HRNotification
from app.main import app
from app.models import GmailAttachment, GmailMessage, User


@pytest.fixture
def setup_api():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Base.metadata.create_all(bind=engine)

    TestSession = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    db = TestSession()

    hr_one = User(
        id=10,
        firebase_uid="test-uid-10",
        email="hr1@example.com",
        full_name="HR One",
        role="hr",
        is_active=True,
    )

    hr_two = User(
        id=20,
        firebase_uid="test-uid-20",
        email="hr2@example.com",
        full_name="HR Two",
        role="hr",
        is_active=True,
    )

    admin = User(
        id=30,
        firebase_uid="test-uid-30",
        email="admin@example.com",
        full_name="Admin",
        role="admin",
        is_active=True,
    )

    message_one = GmailMessage(
        id=101,
        user_id=10,
        gmail_message_id="gmail-message-101",
        sender="candidate@example.com",
        subject="Application for AI Engineer",
        received_at=datetime.now(timezone.utc),
        status="needs_review",
    )

    message_two = GmailMessage(
        id=102,
        user_id=10,
        gmail_message_id="gmail-message-102",
        sender="client@example.com",
        subject="Business enquiry",
        received_at=datetime.now(timezone.utc),
        status="pending",
    )

    foreign_message = GmailMessage(
        id=201,
        user_id=20,
        gmail_message_id="gmail-message-201",
        sender="other@example.com",
        subject="Another HR email",
        received_at=datetime.now(timezone.utc),
        status="needs_review",
    )

    db.add_all([
        hr_one,
        hr_two,
        admin,
        message_one,
        message_two,
        foreign_message,
    ])
    db.commit()

    classification = GmailEmailClassification(
        user_id=10,
        gmail_message_record_id=101,
        thread_id="thread-101",
        email_body="I am applying for the AI Engineer position.",
        email_category="candidate_application",
        confidence=0.97,
        attachment_classifications=[
            {
                "index": 0,
                "document_type": "resume",
                "confidence": 0.98,
                "reason": "Contains candidate experience and skills.",
            }
        ],
        requested_role_hint="AI Engineer",
        classification_summary="Candidate application with a resume.",
        processing_status="needs_review",
        review_status="pending",
        error_message=None,
    )

    notification = HRNotification(
        id=501,
        user_id=10,
        gmail_message_record_id=101,
        notification_type="email_review",
        title="Email requires review",
        message="Please review this candidate email.",
        is_read=False,
    )

    attachment = GmailAttachment(
        id=701,
        gmail_message_id=101,
        gmail_attachment_id="gmail-attachment-701",
        original_filename="candidate_resume.pdf",
        mime_type="application/pdf",
        file_size=2048,
        stored_filename="private-resume-701.pdf",
        status="downloaded",
        processing_status="completed",
        processing_error=None,
        error_message=None,
    )

    db.add_all([
        classification,
        notification,
        attachment,
    ])
    db.commit()
    db.close()

    client = TestClient(app)

    def override_db():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_db

    def set_current_user(user):
        def override_current_user():
            if isinstance(user, Exception):
                raise user
            return user

        app.dependency_overrides[
            dependencies.get_current_user
        ] = override_current_user

    yield client, set_current_user, TestSession

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def make_user(user_id, role="hr"):
    return SimpleNamespace(
        id=user_id,
        role=role,
        is_active=True,
    )


def test_hr_can_list_all_own_emails(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(10))

    response = client.get("/api/v1/gmail/inbox")

    assert response.status_code == 200

    data = response.json()

    assert data["total"] == 2
    assert len(data["emails"]) == 2

    email_ids = {
        email["id"]
        for email in data["emails"]
    }

    assert email_ids == {101, 102}


def test_inbox_includes_emails_without_classification(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(10))

    response = client.get("/api/v1/gmail/inbox")

    assert response.status_code == 200

    emails = response.json()["emails"]

    unclassified = next(
        email for email in emails
        if email["id"] == 102
    )

    assert unclassified["email_category"] is None
    assert unclassified["review_status"] == "not_classified"
    assert unclassified["processing_status"] == "pending"


def test_hr_cannot_see_another_hrs_emails(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(20))

    response = client.get("/api/v1/gmail/inbox")

    assert response.status_code == 200

    data = response.json()

    assert data["total"] == 1
    assert data["emails"][0]["id"] == 201


def test_hr_can_view_email_details_and_attachments(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(10))

    response = client.get("/api/v1/gmail/inbox/101")

    assert response.status_code == 200

    data = response.json()

    assert data["email"]["id"] == 101
    assert data["email"]["sender"] == "candidate@example.com"

    assert data["classification"]["email_category"] == (
        "candidate_application"
    )
    assert data["classification"]["confidence"] == 0.97
    assert data["email_body"] == (
        "I am applying for the AI Engineer position."
    )

    assert len(data["attachments"]) == 1
    assert data["attachments"][0]["filename"] == (
        "candidate_resume.pdf"
    )

    # Internal storage filenames must never be exposed.
    assert "stored_filename" not in data["attachments"][0]


def test_hr_cannot_view_another_hrs_email_details(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(10))

    response = client.get("/api/v1/gmail/inbox/201")

    assert response.status_code == 404


def test_missing_email_returns_404(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(10))

    response = client.get("/api/v1/gmail/inbox/999")

    assert response.status_code == 404


def test_hr_can_filter_inbox_by_review_status(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(10))

    response = client.get(
        "/api/v1/gmail/inbox?review_status=pending"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["total"] == 1
    assert data["emails"][0]["id"] == 101


def test_inbox_pagination_works(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(10))

    response = client.get(
        "/api/v1/gmail/inbox?limit=1&offset=0"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["total"] == 2
    assert len(data["emails"]) == 1


def test_invalid_review_status_returns_422(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(10))

    response = client.get(
        "/api/v1/gmail/inbox?review_status=invalid"
    )

    assert response.status_code == 422


def test_hr_can_list_notifications(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(10))

    response = client.get("/api/v1/gmail/notifications")

    assert response.status_code == 200

    data = response.json()

    assert data["total"] == 1
    assert data["unread_count"] == 1
    assert data["notifications"][0]["id"] == 501


def test_unread_notification_filter_works(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(10))

    response = client.get(
        "/api/v1/gmail/notifications?unread_only=true"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["total"] == 1
    assert data["unread_count"] == 1


def test_hr_can_mark_notification_as_read(setup_api):
    client, set_user, TestSession = setup_api
    set_user(make_user(10))

    response = client.post(
        "/api/v1/gmail/notifications/501/read"
    )

    assert response.status_code == 200
    assert response.json()["is_read"] is True

    with TestSession() as db:
        notification = db.get(HRNotification, 501)
        assert notification.is_read is True


def test_hr_cannot_mark_another_hrs_notification_as_read(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(20))

    response = client.post(
        "/api/v1/gmail/notifications/501/read"
    )

    assert response.status_code == 404


def test_missing_notification_returns_404(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(10))

    response = client.post(
        "/api/v1/gmail/notifications/999/read"
    )

    assert response.status_code == 404


def test_hr_can_mark_email_reviewed_without_modifying_gmail(
    setup_api,
):
    client, set_user, TestSession = setup_api
    set_user(make_user(10))

    response = client.post(
        "/api/v1/gmail/inbox/101/review"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["review_status"] == "reviewed"
    assert data["gmail_modified"] is False

    with TestSession() as db:
        classification = db.scalar(
            select(GmailEmailClassification).where(
                GmailEmailClassification.gmail_message_record_id
                == 101
            )
        )

        message = db.get(GmailMessage, 101)

        assert classification.review_status == "reviewed"

        # The original Gmail processing status remains unchanged.
        assert message.status == "needs_review"


def test_cannot_mark_unclassified_email_as_reviewed(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(10))

    response = client.post(
        "/api/v1/gmail/inbox/102/review"
    )

    assert response.status_code == 409


def test_hr_cannot_mark_another_hrs_email_as_reviewed(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(10))

    response = client.post(
        "/api/v1/gmail/inbox/201/review"
    )

    assert response.status_code == 404


def test_admin_cannot_access_hr_inbox(setup_api):
    client, set_user, _ = setup_api
    set_user(make_user(30, role="admin"))

    response = client.get("/api/v1/gmail/inbox")

    assert response.status_code == 403


def test_unauthenticated_user_cannot_access_hr_inbox(setup_api):
    client, set_user, _ = setup_api

    set_user(
        HTTPException(
            status_code=401,
            detail="Authentication required",
        )
    )

    response = client.get("/api/v1/gmail/inbox")

    assert response.status_code == 401
