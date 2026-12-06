
import hashlib
import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Assessment, Candidate, Job


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/assessments",
    tags=["Candidate Assessments"],
)


class AssessmentSubmission(BaseModel):
    answers: dict[str, int] = Field(default_factory=dict)


def _get_assessment(
    db: Session,
    token: str,
) -> Assessment:
    """Find an assessment using its hashed, one-time access token."""

    if not token or len(token) > 256:
        raise HTTPException(
            status_code=404,
            detail="Assessment not found.",
        )

    token_hash = hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()

    assessment = db.scalar(
        select(Assessment).where(
            Assessment.token_hash == token_hash
        )
    )

    if assessment is None:
        raise HTTPException(
            status_code=404,
            detail="Assessment not found.",
        )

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


def _calculate_result(
    assessment: Assessment,
    job: Job,
) -> None:
    """Calculate the assessment result exclusively on the server."""

    questions = assessment.questions or []

    if not questions:
        raise HTTPException(
            status_code=500,
            detail="Assessment questions are unavailable.",
        )

    answers = assessment.answers or {}
    correct_count = 0

    for index, question in enumerate(questions):
        submitted_option = answers.get(str(index))

        if submitted_option == question.get("correct_option"):
            correct_count += 1

    score = round(
        (correct_count / len(questions)) * 100,
        2,
    )

    assessment.score = score
    assessment.passed = score >= job.assessment_pass_score
    assessment.submitted_at = _utc_now()
    assessment.status = "submitted"

    return


def _finalize_expired_assessment(
    db: Session,
    assessment: Assessment,
    job: Job,
    candidate: Candidate,
) -> None:
    """Finalize an assessment when its server-side timer expires."""

    _calculate_result(assessment, job)

    assessment.status = "expired"

    candidate.status = (
        "assessment_passed"
        if assessment.passed
        else "assessment_failed"
    )

    db.commit()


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


@router.get("/{token}")
def get_assessment(
    token: str,
    db: Session = Depends(get_db),
):
    """Return candidate-safe assessment content."""

    assessment = _get_assessment(db, token)
    candidate, job = _get_related_records(db, assessment)

    if assessment.status not in {"created", "sent", "started"}:
        raise HTTPException(
            status_code=409,
            detail="This assessment is no longer available.",
        )

    questions = []

    for question in assessment.questions or []:
        questions.append({
            "question": question["question"],
            "options": question["options"],
        })

    remaining_seconds = None

    if assessment.status == "started":
        if assessment.expires_at is None:
            raise HTTPException(
                status_code=500,
                detail="Assessment timer information is unavailable.",
            )

        remaining = (
            _ensure_utc(assessment.expires_at) - _utc_now()
        )

        remaining_seconds = max(
            0,
            int(remaining.total_seconds()),
        )

        if remaining_seconds <= 0:
            _finalize_expired_assessment(
                db,
                assessment,
                job,
                candidate,
            )

            raise HTTPException(
                status_code=409,
                detail="The assessment time has expired.",
            )

    return {
        "status": assessment.status,
        "job_title": job.title,
        "question_count": len(questions),
        "duration_minutes": job.assessment_duration_minutes,
        "started_at": assessment.started_at,
        "expires_at": assessment.expires_at,
        "remaining_seconds": remaining_seconds,
        "questions": questions,
    }


@router.post("/{token}/start")
def start_assessment(
    token: str,
    db: Session = Depends(get_db),
):
    """Start the assessment and establish its server-side deadline."""

    assessment = _get_assessment(db, token)
    candidate, job = _get_related_records(db, assessment)

    if assessment.status == "started":
        if assessment.expires_at is None:
            raise HTTPException(
                status_code=500,
                detail="Assessment timer information is unavailable.",
            )

        remaining = (
            _ensure_utc(assessment.expires_at) - _utc_now()
        )

        if remaining.total_seconds() <= 0:
            _finalize_expired_assessment(
                db,
                assessment,
                job,
                candidate,
            )

            raise HTTPException(
                status_code=409,
                detail="The assessment time has expired.",
            )

        return {
            "status": "started",
            "started_at": assessment.started_at,
            "expires_at": assessment.expires_at,
            "remaining_seconds": max(
                0,
                int(remaining.total_seconds()),
            ),
        }

    if assessment.status not in {"created", "sent"}:
        raise HTTPException(
            status_code=409,
            detail="This assessment cannot be started.",
        )

    if not assessment.questions:
        raise HTTPException(
            status_code=500,
            detail="Assessment questions are unavailable.",
        )

    now = _utc_now()

    assessment.started_at = now
    assessment.expires_at = now + timedelta(
        minutes=job.assessment_duration_minutes
    )
    assessment.status = "started"
    candidate.status = "assessment_started"

    db.commit()
    db.refresh(assessment)

    return {
        "status": assessment.status,
        "started_at": assessment.started_at,
        "expires_at": assessment.expires_at,
        "remaining_seconds": (
            job.assessment_duration_minutes * 60
        ),
    }


@router.post("/{token}/submit")
def submit_assessment(
    token: str,
    payload: AssessmentSubmission,
    db: Session = Depends(get_db),
):
    """Accept answers and calculate the result on the server."""

    assessment = _get_assessment(db, token)
    candidate, job = _get_related_records(db, assessment)

    if assessment.status != "started":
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

    assessment.answers = validated_answers

    if _utc_now() >= _ensure_utc(assessment.expires_at):
        _finalize_expired_assessment(
            db,
            assessment,
            job,
            candidate,
        )
    else:
        _calculate_result(assessment, job)

        candidate.status = (
            "assessment_passed"
            if assessment.passed
            else "assessment_failed"
        )

        db.commit()

    db.refresh(assessment)

    return {
        "status": assessment.status,
        "score": assessment.score,
        "passed": assessment.passed,
        "pass_score": job.assessment_pass_score,
        "submitted_at": assessment.submitted_at,
        "question_count": len(assessment.questions or []),
    }
