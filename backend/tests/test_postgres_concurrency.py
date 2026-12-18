"""
Concurrency tests against a real PostgreSQL database.

These run only when TALENTORBIT_TEST_DATABASE_URL points at a disposable,
already-migrated PostgreSQL database (never your real data):

    $env:TALENTORBIT_TEST_DATABASE_URL = "postgresql+psycopg://user:pass@localhost:55433/talentorbit_test"
    .venv\\Scripts\\python -m pytest tests/test_postgres_concurrency.py

The tests create their own rows and remove them afterwards.
"""

import os
import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import sessionmaker

from app.assessment import report_integrity_event, IntegrityEventIn
from app.assessment_service import new_token
from app.models import (
    Assessment, AssessmentIntegrityEvent, Candidate, GmailAttachment, GmailMessage,
    Job, Offer, ResumeIntake, User,
)
from app.offer_service import OfferActionError, accept_offer

DATABASE_URL = os.getenv("TALENTORBIT_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="TALENTORBIT_TEST_DATABASE_URL is not set"
)


@pytest.fixture
def pg():
    engine = create_engine(DATABASE_URL, pool_size=10, max_overflow=10)
    Session = sessionmaker(bind=engine, autoflush=False)
    suffix = uuid.uuid4().hex[:8]

    with Session() as db:
        user = User(firebase_uid=f"conc-{suffix}", email=f"conc-{suffix}@example.com",
                    full_name="Concurrency HR", role="hr", is_active=True)
        db.add(user)
        db.flush()
        job = Job(created_by_user_id=user.id, title="Concurrency Role",
                  description="Concurrency testing role.", required_skills=["python"],
                  minimum_experience=0, is_active=True, total_positions=2,
                  allocated_positions=0)
        db.add(job)
        db.commit()
        ids = {"user": user.id, "job": job.id}

    yield Session, ids

    with Session() as db:
        db.execute(delete(Job).where(Job.id == ids["job"]))
        db.execute(delete(User).where(User.id == ids["user"]))
        db.commit()
    engine.dispose()


def _candidate(db, job_id, index):
    candidate = Candidate(job_id=job_id, full_name=f"Candidate {index}",
                          email=f"c{index}-{uuid.uuid4().hex[:6]}@example.com",
                          skills=[], resume_filename="r.docx", ats_score=90,
                          matched_skills=[], missing_skills=[], status="offer_sent")
    db.add(candidate)
    db.flush()
    return candidate


def test_three_simultaneous_acceptances_never_exceed_two_positions(pg):
    Session, ids = pg
    tokens = []
    with Session() as db:
        for index in range(3):
            candidate = _candidate(db, ids["job"], index)
            raw, token_hash = new_token()
            tokens.append(raw)
            db.add(Offer(candidate_id=candidate.id, job_id=ids["job"], user_id=ids["user"],
                         token_hash=token_hash, status="sent", terms={},
                         expires_at=datetime.now(timezone.utc) + timedelta(days=3)))
        db.commit()

    barrier = threading.Barrier(len(tokens))
    outcomes = []

    def accept(raw):
        with Session() as db:
            barrier.wait()
            try:
                accept_offer(db, raw)
                outcomes.append("accepted")
            except OfferActionError as exc:
                outcomes.append(exc.status_code)

    threads = [threading.Thread(target=accept, args=(raw,)) for raw in tokens]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    with Session() as db:
        job = db.get(Job, ids["job"])
        statuses = sorted(o.status for o in db.scalars(select(Offer).where(Offer.job_id == job.id)))

    assert outcomes.count("accepted") == 2
    assert job.allocated_positions == 2
    assert statuses == ["accepted", "accepted", "position_unavailable"]


def test_same_offer_accepted_concurrently_allocates_once(pg):
    Session, ids = pg
    with Session() as db:
        candidate = _candidate(db, ids["job"], 9)
        raw, token_hash = new_token()
        db.add(Offer(candidate_id=candidate.id, job_id=ids["job"], user_id=ids["user"],
                     token_hash=token_hash, status="sent", terms={},
                     expires_at=datetime.now(timezone.utc) + timedelta(days=3)))
        db.commit()

    barrier = threading.Barrier(5)

    def accept():
        with Session() as db:
            barrier.wait()
            try:
                accept_offer(db, raw)
            except OfferActionError:
                pass

    threads = [threading.Thread(target=accept) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    with Session() as db:
        assert db.get(Job, ids["job"]).allocated_positions == 1


def test_concurrent_integrity_events_are_counted_without_lost_updates(pg, monkeypatch):
    from app import assessment as assessment_module

    monkeypatch.setattr(assessment_module.settings, "assessment_violation_debounce_seconds", 0)
    Session, ids = pg
    with Session() as db:
        candidate = _candidate(db, ids["job"], 20)
        candidate.status = "assessment_started"
        raw, token_hash = new_token()
        message = GmailMessage(user_id=ids["user"], gmail_message_id=f"m-{uuid.uuid4().hex}",
                               status="processed")
        db.add(message)
        db.flush()
        attachment = GmailAttachment(gmail_message_id=message.id, gmail_attachment_id="a1",
                                     original_filename="r.docx", mime_type="application/docx",
                                     file_size=1, status="downloaded")
        db.add(attachment)
        db.flush()
        intake = ResumeIntake(gmail_attachment_id=attachment.id, user_id=ids["user"],
                              skills=[], processing_status="extracted")
        db.add(intake)
        db.flush()
        assessment = Assessment(
            candidate_id=candidate.id, job_id=ids["job"], resume_intake_id=intake.id,
            token_hash=token_hash,
            questions=[{"question": "Q?", "options": ["a", "b", "c", "d"], "correct_option": 0}],
            answers={}, status="started", max_violations=3, violation_count=0,
            started_at=datetime.now(timezone.utc),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        )
        db.add(assessment)
        db.commit()
        assessment_id = assessment.id

    barrier = threading.Barrier(6)
    actions = []

    def report():
        with Session() as db:
            barrier.wait()
            try:
                result = report_integrity_event(raw, IntegrityEventIn(event_type="tab_hidden"), db)
                actions.append(result["action"])
            except HTTPException as exc:
                actions.append(exc.status_code)

    threads = [threading.Thread(target=report) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    with Session() as db:
        assessment = db.get(Assessment, assessment_id)
        counted = db.scalars(
            select(AssessmentIntegrityEvent).where(
                AssessmentIntegrityEvent.assessment_id == assessment_id,
                AssessmentIntegrityEvent.counted.is_(True),
            )
        ).all()

    assert assessment.status == "terminated"
    assert assessment.violation_count == 3
    assert len(counted) == 3
    assert actions.count("terminated") == 1
    assert actions.count(409) == 3
