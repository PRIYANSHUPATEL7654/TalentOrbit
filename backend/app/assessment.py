"""
Candidate-facing assessment API.

Everything that decides an outcome is enforced on the server:
- start rules (policy must be accepted, only once),
- the deadline (expires_at is fixed at start; the client clock is ignored),
- the integrity-violation policy (counted under a row lock, auditable),
- scoring (correct answers never leave the server),
- single submission (a finalized assessment cannot be submitted again).
"""

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Assessment, AssessmentIntegrityEvent, Candidate, Job
from app.security import rate_limit_public


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/assessments",
    tags=["Candidate Assessments"],
    dependencies=[Depends(rate_limit_public)],
)

AVAILABLE_STATUSES = {"created", "sent", "started"}
FINAL_STATUSES = {"submitted", "expired", "terminated"}

IntegrityEventType = Literal[
    "tab_hidden",
    "window_blur",
    "fullscreen_exit",
    "page_exit",
]


class AssessmentSubmission(BaseModel):
    answers: dict[str, int] = Field(default_factory=dict)


class AssessmentStart(BaseModel):
    accept_policy: bool = False


class AnswerSave(BaseModel):
    answers: dict[str, int] = Field(default_factory=dict)


class IntegrityEventIn(BaseModel):
    event_type: IntegrityEventType
    occurred_at: datetime | None = None
    answers: dict[str, int] | None = None


def _get_assessment(
    db: Session,
    token: str,
    lock: bool = False,
) -> Assessment:
    """Find an assessment using its hashed access token."""

    if not token or len(token) > 256:
        raise HTTPException(status_code=404, detail="Assessment not found.")

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()

    query = select(Assessment).where(Assessment.token_hash == token_hash)
    if lock:
        # Serializes concurrent requests for the same assessment on PostgreSQL.
        query = query.with_for_update()

    assessment = db.scalar(query.execution_options(populate_existing=True))

    if assessment is None:
        raise HTTPException(status_code=404, detail="Assessment not found.")

    return assessment


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(value: datetime) -> datetime:
    """Normalize SQLite's potentially naive datetime values."""

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def _get_related_records(
    db: Session,
    assessment: Assessment,
) -> tuple[Candidate, Job]:
    candidate = db.get(Candidate, assessment.candidate_id)
    job = db.get(Job, assessment.job_id)

    if candidate is None or job is None:
        raise HTTPException(
            status_code=404,
            detail="Assessment information is no longer available.",
        )

    return candidate, job


def _score(assessment: Assessment) -> float:
    questions = assessment.questions or []

    if not questions:
        raise HTTPException(
            status_code=500,
            detail="Assessment questions are unavailable.",
        )

    answers = assessment.answers or {}
    correct_count = sum(
        1
        for index, question in enumerate(questions)
        if answers.get(str(index)) == question.get("correct_option")
    )

    return round((correct_count / len(questions)) * 100, 2)


def _is_expired(assessment: Assessment, grace_seconds: int = 0) -> bool:
    if assessment.expires_at is None:
        return False
    deadline = _ensure_utc(assessment.expires_at) + timedelta(seconds=grace_seconds)
    return _utc_now() >= deadline


def finalize_assessment(
    db: Session,
    assessment: Assessment,
    job: Job,
    candidate: Candidate,
    final_status: str,
    reason: str | None = None,
) -> None:
    """
    Score and close an assessment exactly once, then start the offer stage.

    An integrity-terminated assessment is never a pass, regardless of score.
    """

    if assessment.status in FINAL_STATUSES:
        return

    from app.offer_service import create_offer_for_candidate

    score = _score(assessment)
    passed = (
        final_status != "terminated"
        and score >= float(job.assessment_pass_score)
    )

    assessment.score = score
    assessment.passed = passed
    assessment.submitted_at = _utc_now()
    assessment.status = final_status
    assessment.termination_reason = reason

    if final_status == "terminated":
        candidate.status = "assessment_terminated"
    elif passed:
        candidate.status = "assessment_passed"
        create_offer_for_candidate(db, candidate, job, assessment)
    else:
        candidate.status = "assessment_failed"

    db.commit()


def deliver_offer_for_candidate(db: Session, candidate_id: int) -> None:
    """Best-effort delivery after commit; failures stay pending for retry."""

    from app.gmail_service import send_email
    from app.job_matching_service import get_gmail_sender_service
    from app.models import Offer
    from app.offer_service import deliver_offer

    offer = db.scalar(select(Offer).where(Offer.candidate_id == candidate_id))
    if offer is None or offer.status != "pending_delivery":
        return

    try:
        gmail_service = get_gmail_sender_service(db, offer.user_id)
    except Exception:
        logger.exception("Could not authenticate Gmail for offer delivery")
        gmail_service = None

    try:
        deliver_offer(db, offer, gmail_service, send_email)
    except Exception:
        db.rollback()
        logger.exception("Offer delivery raised unexpectedly for offer %s", offer.id)


def _finalize_if_expired(
    db: Session,
    assessment: Assessment,
    job: Job,
    candidate: Candidate,
) -> bool:
    """Close an assessment whose server-side deadline has passed."""

    if assessment.status == "started" and _is_expired(assessment):
        finalize_assessment(db, assessment, job, candidate, "expired", "time_expired")
        deliver_offer_for_candidate(db, candidate.id)
        return True
    return False


def _validate_answers(
    answers: dict[str, int],
    question_count: int,
) -> dict[str, int]:
    validated = {}

    for raw_index, option in answers.items():
        try:
            index = int(raw_index)
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=422,
                detail="An answer contains an invalid question index.",
            ) from None

        if str(index) != raw_index or not 0 <= index < question_count:
            raise HTTPException(
                status_code=422,
                detail="An answer references an invalid question.",
            )

        if isinstance(option, bool) or not isinstance(option, int):
            raise HTTPException(
                status_code=422,
                detail="Answer options must be integers.",
            )

        if not 0 <= option <= 3:
            raise HTTPException(
                status_code=422,
                detail="Answer options must be between 0 and 3.",
            )

        validated[str(index)] = option

    return validated


def _remaining_seconds(assessment: Assessment) -> int | None:
    if assessment.expires_at is None:
        return None
    remaining = _ensure_utc(assessment.expires_at) - _utc_now()
    return max(0, int(remaining.total_seconds()))


def _policy(assessment: Assessment) -> dict:
    max_violations = assessment.max_violations or 3
    return {
        "max_violations": max_violations,
        "violation_count": assessment.violation_count or 0,
        "remaining_violations": max(
            0, max_violations - (assessment.violation_count or 0)
        ),
        "monitored_events": [
            "Switching to another browser tab",
            "Leaving or minimizing the assessment window",
            "Exiting fullscreen mode",
        ],
        "not_collected": [
            "Camera or microphone",
            "Screenshots or screen recording",
            "Keystrokes",
        ],
    }


def _closed_detail(assessment: Assessment) -> str:
    if assessment.status == "terminated":
        return (
            "This assessment was closed automatically after repeated "
            "integrity violations."
        )
    if assessment.status == "expired":
        return "The assessment time has expired."
    if assessment.status == "submitted":
        return "This assessment has already been submitted."
    return "This assessment is no longer available."


@router.get("/{token}")
def get_assessment(
    token: str,
    db: Session = Depends(get_db),
):
    """Return candidate-safe assessment content."""

    assessment = _get_assessment(db, token, lock=True)
    candidate, job = _get_related_records(db, assessment)

    if _finalize_if_expired(db, assessment, job, candidate):
        raise HTTPException(status_code=409, detail="The assessment time has expired.")

    if assessment.status not in AVAILABLE_STATUSES:
        db.rollback()
        raise HTTPException(status_code=409, detail=_closed_detail(assessment))

    questions = [
        {
            "question": question["question"],
            "options": question["options"],
            "topic": question.get("topic"),
        }
        for question in assessment.questions or []
    ]

    response = {
        "status": assessment.status,
        "job_title": job.title,
        "candidate_name": candidate.full_name,
        "question_count": len(questions),
        "duration_minutes": job.assessment_duration_minutes,
        "pass_score": job.assessment_pass_score,
        "started_at": assessment.started_at,
        "expires_at": assessment.expires_at,
        "remaining_seconds": (
            _remaining_seconds(assessment)
            if assessment.status == "started"
            else None
        ),
        "saved_answers": (
            assessment.answers or {} if assessment.status == "started" else {}
        ),
        "integrity_policy": _policy(assessment),
        "questions": questions,
    }
    db.rollback()
    return response


@router.post("/{token}/start")
def start_assessment(
    token: str,
    payload: AssessmentStart | None = None,
    db: Session = Depends(get_db),
):
    """Start the assessment and establish its server-side deadline."""

    assessment = _get_assessment(db, token, lock=True)
    candidate, job = _get_related_records(db, assessment)

    if assessment.status == "started":
        if _finalize_if_expired(db, assessment, job, candidate):
            raise HTTPException(status_code=409, detail="The assessment time has expired.")

        response = {
            "status": "started",
            "started_at": assessment.started_at,
            "expires_at": assessment.expires_at,
            "remaining_seconds": _remaining_seconds(assessment),
            "integrity_policy": _policy(assessment),
        }
        db.rollback()
        return response

    if assessment.status not in {"created", "sent"}:
        db.rollback()
        raise HTTPException(status_code=409, detail=_closed_detail(assessment))

    if payload is None or not payload.accept_policy:
        db.rollback()
        raise HTTPException(
            status_code=422,
            detail=(
                "You must read and accept the assessment integrity policy "
                "before starting."
            ),
        )

    if not assessment.questions:
        raise HTTPException(
            status_code=500,
            detail="Assessment questions are unavailable.",
        )

    now = _utc_now()

    assessment.started_at = now
    assessment.policy_accepted_at = now
    assessment.expires_at = now + timedelta(
        minutes=job.assessment_duration_minutes
    )
    assessment.status = "started"
    assessment.answers = {}
    candidate.status = "assessment_started"

    db.commit()
    db.refresh(assessment)

    return {
        "status": assessment.status,
        "started_at": assessment.started_at,
        "expires_at": assessment.expires_at,
        "remaining_seconds": job.assessment_duration_minutes * 60,
        "integrity_policy": _policy(assessment),
    }


@router.put("/{token}/answers")
def save_answers(
    token: str,
    payload: AnswerSave,
    db: Session = Depends(get_db),
):
    """Autosave the candidate's latest valid answers on the server."""

    assessment = _get_assessment(db, token, lock=True)
    candidate, job = _get_related_records(db, assessment)

    if _finalize_if_expired(db, assessment, job, candidate):
        raise HTTPException(status_code=409, detail="The assessment time has expired.")

    if assessment.status != "started":
        db.rollback()
        raise HTTPException(status_code=409, detail=_closed_detail(assessment))

    assessment.answers = _validate_answers(
        payload.answers, len(assessment.questions or [])
    )
    assessment.answers_saved_at = _utc_now()
    db.commit()

    return {
        "saved": True,
        "answers_saved": len(assessment.answers or {}),
        "remaining_seconds": _remaining_seconds(assessment),
    }


@router.post("/{token}/integrity-events")
def report_integrity_event(
    token: str,
    payload: IntegrityEventIn,
    db: Session = Depends(get_db),
):
    """
    Record an integrity signal and apply the violation policy on the server.

    1st counted violation -> warning, 2nd -> final warning, 3rd (configurable)
    -> automatic termination. Signals arriving within the debounce window of a
    counted violation (e.g. blur + visibilitychange from one tab switch) are
    recorded for audit but not counted twice.
    """

    assessment = _get_assessment(db, token, lock=True)
    candidate, job = _get_related_records(db, assessment)

    if _finalize_if_expired(db, assessment, job, candidate):
        raise HTTPException(status_code=409, detail="The assessment time has expired.")

    if assessment.status != "started":
        db.rollback()
        raise HTTPException(status_code=409, detail=_closed_detail(assessment))

    if payload.answers is not None:
        try:
            assessment.answers = _validate_answers(
                payload.answers, len(assessment.questions or [])
            )
            assessment.answers_saved_at = _utc_now()
        except HTTPException:
            # Keep the previously saved valid answers.
            pass

    now = _utc_now()
    max_violations = assessment.max_violations or 3
    last = assessment.last_violation_at
    debounce = timedelta(seconds=settings.assessment_violation_debounce_seconds)

    counted = last is None or now - _ensure_utc(last) >= debounce

    if counted:
        assessment.violation_count = (assessment.violation_count or 0) + 1
        assessment.last_violation_at = now
        count = assessment.violation_count
        if count >= max_violations:
            action = "terminated"
        elif count == max_violations - 1:
            action = "final_warning"
        else:
            action = "warning"
    else:
        action = "ignored_duplicate"

    db.add(
        AssessmentIntegrityEvent(
            assessment_id=assessment.id,
            event_type=payload.event_type,
            counted=counted,
            violation_number=assessment.violation_count if counted else None,
            action=action,
            client_reported_at=payload.occurred_at,
        )
    )

    if action == "terminated":
        finalize_assessment(
            db,
            assessment,
            job,
            candidate,
            "terminated",
            reason="integrity_violation_limit",
        )
    else:
        db.commit()

    return {
        "action": action,
        "status": assessment.status,
        "violation_count": assessment.violation_count,
        "max_violations": max_violations,
        "remaining_violations": max(0, max_violations - assessment.violation_count),
    }


@router.post("/{token}/submit")
def submit_assessment(
    token: str,
    payload: AssessmentSubmission,
    db: Session = Depends(get_db),
):
    """Accept answers and calculate the result on the server, exactly once."""

    assessment = _get_assessment(db, token, lock=True)
    candidate, job = _get_related_records(db, assessment)

    if assessment.status != "started":
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="This assessment is not accepting submissions.",
        )

    if assessment.expires_at is None:
        raise HTTPException(
            status_code=500,
            detail="Assessment timer information is unavailable.",
        )

    validated_answers = _validate_answers(
        payload.answers,
        len(assessment.questions or []),
    )

    if _is_expired(assessment, settings.assessment_submit_grace_seconds):
        # Too late: keep only the answers saved before the deadline.
        finalize_assessment(db, assessment, job, candidate, "expired", "time_expired")
    else:
        assessment.answers = validated_answers
        assessment.answers_saved_at = _utc_now()
        finalize_assessment(db, assessment, job, candidate, "submitted")

    deliver_offer_for_candidate(db, candidate.id)
    db.refresh(assessment)

    return {
        "status": assessment.status,
        "score": assessment.score,
        "passed": assessment.passed,
        "pass_score": job.assessment_pass_score,
        "submitted_at": assessment.submitted_at,
        "question_count": len(assessment.questions or []),
    }
