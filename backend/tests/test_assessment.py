
import hashlib
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import (
    Assessment,
    Candidate,
    GmailAttachment,
    GmailMessage,
    Job,
    ResumeIntake,
    User,
)


RAW_TOKEN = "test-assessment-token-123456789"
QUESTIONS = [
    {
        "question": "Which keyword defines a function in Python?",
        "options": ["func", "def", "function", "method"],
        "correct_option": 1,
        "explanation": "Python uses def to define functions.",
    },
    {
        "question": "Which data structure stores unique values?",
        "options": ["List", "Tuple", "Set", "String"],
        "correct_option": 2,
        "explanation": "A set stores unique values.",
    },
    {
        "question": "Which HTTP method is normally used to retrieve data?",
        "options": ["POST", "GET", "DELETE", "PATCH"],
        "correct_option": 1,
        "explanation": "GET retrieves a resource.",
    },
]


@pytest.fixture
def setup_assessment_api():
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

    user = User(
        id=1,
        firebase_uid="assessment-test-user",
        email="hr@example.com",
        full_name="Assessment Test HR",
        role="hr",
        is_active=True,
    )

    job = Job(
        id=1,
        created_by_user_id=1,
        title="Python Developer",
        description="Python backend development role.",
        required_skills=["Python", "FastAPI"],
        minimum_experience=0,
        assessment_pass_score=70,
        assessment_question_count=3,
        assessment_duration_minutes=60,
    )

    message = GmailMessage(
        id=1,
        user_id=1,
        gmail_message_id="assessment-test-message",
    )

    attachment = GmailAttachment(
        id=1,
        gmail_message_id=1,
        gmail_attachment_id="assessment-test-attachment",
        original_filename="candidate_resume.pdf",
        mime_type="application/pdf",
    )

    resume = ResumeIntake(
        id=1,
        gmail_attachment_id=1,
        user_id=1,
        full_name="Test Candidate",
        email="candidate@example.com",
        processing_status="extracted",
    )

    candidate = Candidate(
        id=1,
        job_id=1,
        full_name="Test Candidate",
        email="candidate@example.com",
        resume_filename="candidate_resume.pdf",
        resume_intake_id=1,
        status="assessment_pending",
    )

    assessment = Assessment(
        id=1,
        candidate_id=1,
        job_id=1,
        resume_intake_id=1,
        token_hash=hashlib.sha256(
            RAW_TOKEN.encode("utf-8")
        ).hexdigest(),
        questions=QUESTIONS,
        answers={},
        status="sent",
    )

    db.add_all([
        user,
        job,
        message,
        attachment,
        resume,
        candidate,
        assessment,
    ])
    db.commit()

    def override_get_db():
        yield db

    previous_override = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            yield client, db, RAW_TOKEN
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous_override

        db.close()
        engine.dispose()


def test_candidate_can_view_assessment_without_correct_answers(
    setup_assessment_api,
):
    client, _, token = setup_assessment_api

    response = client.get(
        f"/api/v1/assessments/{token}"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["job_title"] == "Python Developer"
    assert data["question_count"] == 3
    assert len(data["questions"]) == 3

    for question in data["questions"]:
        assert "question" in question
        assert "options" in question
        assert "correct_option" not in question
        assert "explanation" not in question


def test_invalid_assessment_token_returns_404(
    setup_assessment_api,
):
    client, _, _ = setup_assessment_api

    response = client.get(
        "/api/v1/assessments/invalid-token"
    )

    assert response.status_code == 404


def test_candidate_can_start_assessment(
    setup_assessment_api,
):
    client, db, token = setup_assessment_api

    response = client.post(
        f"/api/v1/assessments/{token}/start",
        json={"accept_policy": True},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "started"
    assert data["remaining_seconds"] == 3600
    assert data["expires_at"] is not None

    db.expire_all()

    assessment = db.get(Assessment, 1)
    candidate = db.get(Candidate, 1)

    assert assessment.status == "started"
    assert assessment.started_at is not None
    assert assessment.expires_at is not None
    assert candidate.status == "assessment_started"


def test_starting_assessment_again_does_not_reset_timer(
    setup_assessment_api,
):
    client, _, token = setup_assessment_api

    first_response = client.post(
        f"/api/v1/assessments/{token}/start",
        json={"accept_policy": True},
    )

    assert first_response.status_code == 200

    first_expiry = first_response.json()["expires_at"]

    second_response = client.post(
        f"/api/v1/assessments/{token}/start",
        json={"accept_policy": True},
    )

    assert second_response.status_code == 200

    assert second_response.json()["expires_at"] == first_expiry


def test_candidate_can_submit_and_pass_assessment(
    setup_assessment_api,
):
    client, db, token = setup_assessment_api

    start_response = client.post(
        f"/api/v1/assessments/{token}/start",
        json={"accept_policy": True},
    )

    assert start_response.status_code == 200

    response = client.post(
        f"/api/v1/assessments/{token}/submit",
        json={
            "answers": {
                "0": 1,
                "1": 2,
                "2": 1,
            }
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "submitted"
    assert data["score"] == 100
    assert data["passed"] is True

    db.expire_all()

    assessment = db.get(Assessment, 1)
    candidate = db.get(Candidate, 1)

    assert assessment.score == 100
    assert assessment.passed is True
    assert assessment.submitted_at is not None
    # A passing candidate automatically proceeds to the offer stage.
    assert candidate.status in {"offer_pending", "offer_sent"}


def test_candidate_can_submit_and_fail_assessment(
    setup_assessment_api,
):
    client, db, token = setup_assessment_api

    client.post(
        f"/api/v1/assessments/{token}/start",
        json={"accept_policy": True},
    )

    response = client.post(
        f"/api/v1/assessments/{token}/submit",
        json={
            "answers": {
                "0": 0,
                "1": 0,
                "2": 0,
            }
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["score"] == 0
    assert data["passed"] is False

    db.expire_all()

    candidate = db.get(Candidate, 1)

    assert candidate.status == "assessment_failed"


def test_submission_rejects_invalid_question_index(
    setup_assessment_api,
):
    client, _, token = setup_assessment_api

    client.post(
        f"/api/v1/assessments/{token}/start",
        json={"accept_policy": True},
    )

    response = client.post(
        f"/api/v1/assessments/{token}/submit",
        json={
            "answers": {
                "99": 1,
            }
        },
    )

    assert response.status_code == 422


def test_submission_rejects_invalid_option(
    setup_assessment_api,
):
    client, _, token = setup_assessment_api

    client.post(
        f"/api/v1/assessments/{token}/start",
        json={"accept_policy": True},
    )

    response = client.post(
        f"/api/v1/assessments/{token}/submit",
        json={
            "answers": {
                "0": 5,
            }
        },
    )

    assert response.status_code == 422


def test_expired_assessment_is_finalized_by_server(
    setup_assessment_api,
):
    client, db, token = setup_assessment_api

    client.post(
        f"/api/v1/assessments/{token}/start",
        json={"accept_policy": True},
    )

    assessment = db.get(Assessment, 1)

    assessment.answers = {
        "0": 1,
        "1": 2,
    }

    # Past the deadline and beyond the submission grace period.
    assessment.expires_at = (
        datetime.now(timezone.utc) - timedelta(minutes=5)
    )

    db.commit()

    response = client.post(
        f"/api/v1/assessments/{token}/submit",
        json={
            "answers": {
                "0": 1,
                "1": 2,
            }
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "expired"
    assert data["score"] == pytest.approx(66.67)
    assert data["passed"] is False

    db.expire_all()

    candidate = db.get(Candidate, 1)

    assert candidate.status == "assessment_failed"


def test_submitted_assessment_cannot_be_submitted_again(
    setup_assessment_api,
):
    client, _, token = setup_assessment_api

    client.post(
        f"/api/v1/assessments/{token}/start",
        json={"accept_policy": True},
    )

    first_response = client.post(
        f"/api/v1/assessments/{token}/submit",
        json={"answers": {"0": 1, "1": 2, "2": 1}},
    )

    assert first_response.status_code == 200

    second_response = client.post(
        f"/api/v1/assessments/{token}/submit",
        json={"answers": {}},
    )

    assert second_response.status_code == 409
