
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from types import SimpleNamespace

from app import dependencies
from app.database import Base, get_db
from app.main import app
from app.models import User, GmailConnection, GmailMessage
import app.main as main_module


@pytest.fixture
def sync_test_environment(monkeypatch):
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

    hr_user = User(
        id=10,
        firebase_uid="gmail-sync-test-uid",
        email="hr@example.com",
        full_name="Test HR",
        role="hr",
        is_active=True,
    )

    connection = GmailConnection(
        id=1,
        user_id=10,
        gmail_address="hr@gmail.com",
        encrypted_refresh_token="test-encrypted-token",
        scopes=["https://www.googleapis.com/auth/gmail.readonly"],
        recruitment_sync_started_at=None,
    )

    db.add_all([hr_user, connection])
    db.commit()
    db.close()

    def override_db():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    def override_current_user():
        return SimpleNamespace(
            id=10,
            firebase_uid="gmail-sync-test-uid",
            email="hr@example.com",
            full_name="Test HR",
            role="hr",
            is_active=True,
        )

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[
        dependencies.get_current_user
    ] = override_current_user

    # Use SQLite's equivalent of PostgreSQL ON CONFLICT.
    monkeypatch.setattr(
        main_module,
        "pg_insert",
        sqlite_insert,
    )

    # Prevent real Gmail authentication.
    monkeypatch.setattr(
        main_module,
        "build_authenticated_gmail_service",
        lambda token: object(),
    )

    # Prevent actual candidate processing.
    monkeypatch.setattr(
        main_module,
        "process_gmail_inbox_message",
        lambda **kwargs: {
            "status": "processed",
            "attachments_found": 0,
            "attachments_downloaded": 0,
            "resumes_processed": 0,
            "resume_processing_failed": 0,
            "matches_evaluated": 0,
            "notification_created": False,
        },
    )

    client = TestClient(app)

    yield client, TestSession

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_first_sync_enforces_activation_cutoff_and_pagination(
    sync_test_environment,
    monkeypatch,
):
    client, TestSession = sync_test_environment

    requested_pages = []

    def mock_list_messages(
        gmail_service,
        page_token=None,
        max_results=500,
        after_timestamp=None,
    ):
        requested_pages.append(
            {
                "page_token": page_token,
                "max_results": max_results,
                "after_timestamp": after_timestamp,
            }
        )

        if page_token is None:
            return {
                "messages": [{"id": "message-old"}],
                "nextPageToken": "page-2",
            }

        return {
            "messages": [{"id": "message-new"}],
        }

    monkeypatch.setattr(
        main_module,
        "list_inbox_messages",
        mock_list_messages,
    )

    def mock_metadata(gmail_service, message_id):
        # The activation cutoff is established immediately
        # before Gmail listing. This message is deliberately
        # old enough to be rejected.
        if message_id == "message-old":
            received_at = datetime.now(timezone.utc) - timedelta(days=1)
        else:
            received_at = datetime.now(timezone.utc)

        return {
            "gmail_message_id": message_id,
            "sender": "candidate@example.com",
            "subject": "Application",
            "received_at": int(received_at.timestamp() * 1000),
        }

    monkeypatch.setattr(
        main_module,
        "get_message_metadata",
        mock_metadata,
    )

    response = client.post("/api/v1/gmail/sync")

    assert response.status_code == 200

    data = response.json()

    assert data["messages_found"] == 2
    assert data["pages_fetched"] == 2
    assert data["new_messages_registered"] == 1

    assert len(requested_pages) == 2
    assert requested_pages[0]["page_token"] is None
    assert requested_pages[1]["page_token"] == "page-2"

    assert all(
        page["max_results"] == 500
        for page in requested_pages
    )

    with TestSession() as db:
        connection = db.scalar(
            select(GmailConnection).where(
                GmailConnection.user_id == 10
            )
        )

        messages = db.scalars(
            select(GmailMessage).where(
                GmailMessage.user_id == 10
            )
        ).all()

        assert connection.recruitment_sync_started_at is not None

        assert len(messages) == 1
        assert messages[0].gmail_message_id == "message-new"


def test_subsequent_sync_uses_two_day_recovery_window(
    sync_test_environment,
    monkeypatch,
):
    client, TestSession = sync_test_environment

    activation_time = datetime.now(timezone.utc) - timedelta(days=10)

    with TestSession() as db:
        connection = db.scalar(
            select(GmailConnection).where(
                GmailConnection.user_id == 10
            )
        )

        connection.recruitment_sync_started_at = activation_time
        db.commit()

    requested_cutoffs = []

    def mock_list_messages(
        gmail_service,
        page_token=None,
        max_results=500,
        after_timestamp=None,
    ):
        requested_cutoffs.append(after_timestamp)
        return {"messages": []}

    monkeypatch.setattr(
        main_module,
        "list_inbox_messages",
        mock_list_messages,
    )

    response = client.post("/api/v1/gmail/sync")

    assert response.status_code == 200
    assert len(requested_cutoffs) == 1

    expected_cutoff = int(
        (datetime.now(timezone.utc) - timedelta(days=2)).timestamp()
    )

    # Allow a small execution-time difference.
    assert abs(requested_cutoffs[0] - expected_cutoff) <= 2


def test_recovery_never_goes_before_activation_cutoff(
    sync_test_environment,
    monkeypatch,
):
    client, TestSession = sync_test_environment

    activation_time = datetime.now(timezone.utc) - timedelta(hours=12)

    with TestSession() as db:
        connection = db.scalar(
            select(GmailConnection).where(
                GmailConnection.user_id == 10
            )
        )

        connection.recruitment_sync_started_at = activation_time
        db.commit()

    requested_cutoffs = []

    def mock_list_messages(
        gmail_service,
        page_token=None,
        max_results=500,
        after_timestamp=None,
    ):
        requested_cutoffs.append(after_timestamp)
        return {"messages": []}

    monkeypatch.setattr(
        main_module,
        "list_inbox_messages",
        mock_list_messages,
    )

    response = client.post("/api/v1/gmail/sync")

    assert response.status_code == 200

    assert requested_cutoffs == [
        int(activation_time.timestamp())
    ]
def test_registration_failure_does_not_block_later_messages(
    sync_test_environment,
    monkeypatch,
):
    client, TestSession = sync_test_environment

    # Simulate a database error for one specific Gmail message.
    with TestSession() as db:
        db.connection().exec_driver_sql(
            """
            CREATE TRIGGER reject_bad_gmail_message
            BEFORE INSERT ON gmail_messages
            WHEN NEW.gmail_message_id = 'message-bad'
            BEGIN
                SELECT RAISE(ABORT, 'simulated registration failure');
            END;
            """
        )
        db.commit()

    monkeypatch.setattr(
        main_module,
        "list_inbox_messages",
        lambda *args, **kwargs: {
            "messages": [
                {"id": "message-bad"},
                {"id": "message-good"},
            ]
        },
    )

    def mock_metadata(gmail_service, message_id):
        received_at = datetime.now(timezone.utc)
        return {
            "gmail_message_id": message_id,
            "sender": "candidate@example.com",
            "subject": "Application",
            "received_at": int(received_at.timestamp() * 1000),
        }

    monkeypatch.setattr(
        main_module,
        "get_message_metadata",
        mock_metadata,
    )

    response = client.post("/api/v1/gmail/sync")

    assert response.status_code == 200

    data = response.json()
    assert data["messages_found"] == 2
    assert data["new_messages_registered"] == 1
    assert data["failed_messages"] == 1

    with TestSession() as db:
        messages = db.scalars(
            select(GmailMessage).where(
                GmailMessage.user_id == 10
            )
        ).all()

        assert len(messages) == 1
        assert messages[0].gmail_message_id == "message-good"