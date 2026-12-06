
import pytest

import test_resume_validation
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import (
    User,
    Job,
    Candidate,
    GmailConnection,
    GmailMessage,
    GmailAttachment,
    ResumeIntake,
    JobMatch,
    Assessment,
)
from app.ai_schemas import ResumeEvaluation
import app.job_matching_service as matching_service


GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"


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
        firebase_uid="matching-test-user",
        email="matching@example.com",
        full_name="Matching Test User",
        role="hr",
        is_active=True,
    )

    other_user = User(
        firebase_uid="other-matching-user",
        email="other@example.com",
        full_name="Other HR",
        role="hr",
        is_active=True,
    )

    db.add_all([user, other_user])
    db.flush()

    gmail_connection = GmailConnection(
        user_id=user.id,
        gmail_address="recruitment@example.com",
        encrypted_refresh_token="encrypted-test-token",
        scopes=[
            "https://www.googleapis.com/auth/gmail.readonly",
            GMAIL_SEND_SCOPE,
        ],
    )

    db.add(gmail_connection)
    db.flush()

    message = GmailMessage(
        user_id=user.id,
        gmail_message_id="matching-test-message",
        sender="candidate@example.com",
        subject="AI Engineer Application",
        status="pending",
    )

    db.add(message)
    db.flush()

    attachment = GmailAttachment(
        gmail_message_id=message.id,
        gmail_attachment_id="matching-test-attachment",
        original_filename="resume.pdf",
        mime_type="application/pdf",
        file_size=1024,
        stored_filename="resume.pdf",
        status="downloaded",
        processing_status="completed",
    )

    db.add(attachment)
    db.flush()

    intake = ResumeIntake(
        gmail_attachment_id=attachment.id,
        user_id=user.id,
        full_name="Test Candidate",
        email="candidate@example.com",
        skills=["Python", "FastAPI"],
        experience_years=2.0,
        education="B.Tech Computer Science",
        processing_status="extracted",
    )

    db.add(intake)

    job = Job(
        created_by_user_id=user.id,
        title="Python Developer",
        description="Develop backend applications using Python.",
        required_skills=["Python", "FastAPI"],
        minimum_experience=1.0,
        is_active=True,
    )

    second_job = Job(
        created_by_user_id=user.id,
        title="AI Engineer",
        description="Build AI and machine learning applications.",
        required_skills=["Python", "Machine Learning"],
        minimum_experience=0.0,
        is_active=True,
    )

    inactive_job = Job(
        created_by_user_id=user.id,
        title="Closed Developer Position",
        description="This position is closed.",
        required_skills=["Python"],
        minimum_experience=0.0,
        is_active=False,
    )

    other_user_job = Job(
        created_by_user_id=other_user.id,
        title="Other HR Job",
        description="This job belongs to another HR account.",
        required_skills=["Python"],
        minimum_experience=0.0,
        is_active=True,
    )

    db.add_all([
        job,
        second_job,
        inactive_job,
        other_user_job,
    ])

    db.commit()

    db.refresh(user)
    db.refresh(other_user)
    db.refresh(intake)

    return engine, db, user, other_user, intake


def mock_evaluation():
    return ResumeEvaluation(
        technical_skills_score=25,
        project_experience_score=20,
        professional_experience_score=12,
        job_description_alignment_score=13,
        education_certifications_score=5,
        achievements_score=8,
        role_suitability_score=90,
        matched_skills=["Python", "FastAPI"],
        missing_skills=[],
        strengths=["Strong Python experience"],
        gaps=["Limited professional experience"],
        evidence=["Python backend projects"],
        evaluation_summary="Good candidate for this position.",
    )


def mock_assessment(db, candidate, job, resume_intake_id):
    assessment = Assessment(
        candidate_id=candidate.id,
        job_id=job.id,
        resume_intake_id=resume_intake_id,
        token_hash=f"{candidate.id:032x}{resume_intake_id:032x}",
        questions=[],
        answers={},
        status="created",
    )

    db.add(assessment)
    db.commit()
    db.refresh(assessment)

    return {
        "assessment_id": assessment.id,
        "assessment_url": (
            "http://localhost:5173/assessment/test-token"
        ),
        "question_count": 45,
        "duration_minutes": 60,
    }


def configure_invitation_mocks(monkeypatch):
    sent_emails = []

    monkeypatch.setattr(
        matching_service,
        "create_assessment",
        lambda **kwargs: mock_assessment(**kwargs),
    )

    monkeypatch.setattr(
        matching_service,
        "build_authenticated_gmail_service",
        lambda token: object(),
    )

    monkeypatch.setattr(
        matching_service,
        "send_email",
        lambda **kwargs: sent_emails.append(kwargs),
    )

    return sent_emails


def prepare_resume(monkeypatch, tmp_path):
    resume_file = tmp_path / "resume.pdf"
    resume_file.write_bytes(b"test resume content")

    monkeypatch.setattr(
        matching_service,
        "RESUME_STORAGE_DIR",
        tmp_path,
    )

    monkeypatch.setattr(
        matching_service,
        "extract_text",
        lambda filename, content: "Python FastAPI backend developer.",
    )


def test_successful_job_matching(monkeypatch, tmp_path):
    engine, db, user, _, intake = create_test_database()

    try:
        prepare_resume(monkeypatch, tmp_path)
        sent_emails = configure_invitation_mocks(monkeypatch)

        monkeypatch.setattr(
            matching_service,
            "evaluate_resume_for_job",
            lambda **kwargs: mock_evaluation(),
        )

        result = matching_service.evaluate_resume_intake_for_active_jobs(
            db,
            intake.id,
            user.id,
        )

        matches = db.query(JobMatch).filter_by(
            resume_intake_id=intake.id
        ).all()

        candidates = db.query(Candidate).filter_by(
            resume_intake_id=intake.id
        ).all()

        assessments = db.query(Assessment).filter_by(
            resume_intake_id=intake.id
        ).all()

        assert result["jobs_found"] == 2
        assert result["evaluated"] == 2
        assert result["failed"] == 0
        assert result["skipped"] == 0

        assert len(matches) == 2
        assert len(candidates) == 2
        assert len(assessments) == 2

        for match in matches:
            assert match.status == "completed"
            assert match.ats_score == 83
            assert match.role_suitability_score == 90
            assert match.evaluation_data["evaluation_summary"] == (
                "Good candidate for this position."
            )

        for assessment in assessments:
            assert assessment.status == "sent"
            assert assessment.sent_at is not None

        assert len(sent_emails) == 2

        for email in sent_emails:
            assert email["recipient"] == "candidate@example.com"
            assert "Assessment Invitation" in email["subject"]
            assert "/assessment/" in email["body"]

    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_completed_matches_are_not_evaluated_again(
    monkeypatch, tmp_path
):
    engine, db, user, _, intake = create_test_database()

    try:
        prepare_resume(monkeypatch, tmp_path)

        job = db.query(Job).filter_by(
            created_by_user_id=user.id,
            is_active=True,
        ).first()

        other_active_jobs = db.query(Job).filter_by(
            created_by_user_id=user.id,
            is_active=True,
        ).all()

        for active_job in other_active_jobs:
            if active_job.id != job.id:
                active_job.is_active = False

        db.commit()

        existing_match = JobMatch(
            resume_intake_id=intake.id,
            job_id=job.id,
            user_id=user.id,
            ats_score=83,
            role_suitability_score=90,
            evaluation_data={
                "matched_skills": ["Python"],
                "missing_skills": [],
            },
            status="completed",
        )

        db.add(existing_match)
        db.commit()

        def unexpected_evaluation(**kwargs):
            raise AssertionError(
                "Completed match was evaluated again."
            )

        monkeypatch.setattr(
            matching_service,
            "evaluate_resume_for_job",
            unexpected_evaluation,
        )

        sent_emails = configure_invitation_mocks(monkeypatch)

        result = matching_service.evaluate_resume_intake_for_active_jobs(
            db,
            intake.id,
            user.id,
        )

        assert result["skipped"] == 1
        assert result["evaluated"] == 0
        assert result["failed"] == 0

        # A completed match may still need candidate synchronization
        # and its first assessment invitation.
        assert len(sent_emails) == 1

    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_other_hr_cannot_access_resume_intake():
    engine, db, user, other_user, intake = create_test_database()

    try:
        with pytest.raises(ValueError, match="not found"):
            matching_service.evaluate_resume_intake_for_active_jobs(
                db,
                intake.id,
                other_user.id,
            )

        assert db.query(JobMatch).count() == 0

    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_gemini_failure_does_not_fail_resume_extraction(
    monkeypatch, tmp_path
):
    engine, db, user, _, intake = create_test_database()

    try:
        prepare_resume(monkeypatch, tmp_path)

        def failed_evaluation(**kwargs):
            raise RuntimeError("Gemini unavailable.")

        monkeypatch.setattr(
            matching_service,
            "evaluate_resume_for_job",
            failed_evaluation,
        )

        result = matching_service.evaluate_resume_intake_for_active_jobs(
            db,
            intake.id,
            user.id,
        )

        db.refresh(intake)

        matches = db.query(JobMatch).filter_by(
            resume_intake_id=intake.id
        ).all()

        assert result["failed"] == 2
        assert len(matches) == 2

        assert all(match.status == "failed" for match in matches)
        assert intake.processing_status == "extracted"

    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_failed_match_can_be_retried(monkeypatch, tmp_path):
    engine, db, user, _, intake = create_test_database()

    try:
        prepare_resume(monkeypatch, tmp_path)
        sent_emails = configure_invitation_mocks(monkeypatch)

        job = db.query(Job).filter_by(
            created_by_user_id=user.id,
            is_active=True,
        ).first()

        failed_match = JobMatch(
            resume_intake_id=intake.id,
            job_id=job.id,
            user_id=user.id,
            status="failed",
            error_message="Previous Gemini failure.",
        )

        db.add(failed_match)
        db.commit()

        monkeypatch.setattr(
            matching_service,
            "evaluate_resume_for_job",
            lambda **kwargs: mock_evaluation(),
        )

        result = matching_service.evaluate_resume_intake_for_active_jobs(
            db,
            intake.id,
            user.id,
        )

        db.refresh(failed_match)

        assert failed_match.status == "completed"
        assert failed_match.ats_score == 83
        assert failed_match.error_message is None

        assert result["evaluated"] == 2
        assert result["failed"] == 0
        assert len(sent_emails) == 2

    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
