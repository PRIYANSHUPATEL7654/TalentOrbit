"""
Recruitment recovery sweep, run at the end of every Gmail synchronization.

It makes the pipeline self-healing: nothing that failed because Gemini or
Gmail was temporarily unavailable is lost or permanently stuck. Every item is
processed in isolation, so one failure never blocks the others.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Assessment, Candidate, Job, JobMatch, Offer


logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def run_recruitment_recovery(db: Session, user_id: int, gmail_service=None) -> dict:
    from app.assessment import finalize_assessment
    from app.gmail_service import send_email
    from app.job_matching_service import (
        attempted_this_run,
        ensure_assessment_invitation,
        evaluate_resume_intake_for_active_jobs,
    )
    from app.offer_service import deliver_offer, expire_if_needed

    summary = {
        "assessments_expired": 0,
        "evaluations_retried": 0,
        "invitations_retried": 0,
        "offers_delivered": 0,
        "offers_expired": 0,
        "errors": 0,
    }
    now = _now()

    # 1. Close assessments whose server-side deadline has passed.
    overdue = db.scalars(
        select(Assessment)
        .join(Job, Job.id == Assessment.job_id)
        .where(
            Job.created_by_user_id == user_id,
            Assessment.status == "started",
            Assessment.expires_at < now,
        )
    ).all()
    for assessment in overdue:
        try:
            candidate = db.get(Candidate, assessment.candidate_id)
            job = db.get(Job, assessment.job_id)
            finalize_assessment(db, assessment, job, candidate, "expired", "time_expired")
            summary["assessments_expired"] += 1
        except Exception:
            db.rollback()
            summary["errors"] += 1
            logger.exception("Could not finalize overdue assessment %s", assessment.id)

    # 2. Retry failed (or abandoned) AI evaluations for active jobs.
    stale_pending = now - timedelta(minutes=30)
    retry_matches = db.execute(
        select(JobMatch.resume_intake_id, JobMatch.job_id)
        .join(Job, Job.id == JobMatch.job_id)
        .where(
            JobMatch.user_id == user_id,
            Job.is_active.is_(True),
            JobMatch.attempt_count < settings.job_match_max_attempts,
            or_(
                JobMatch.status == "failed",
                (JobMatch.status == "pending") & (JobMatch.updated_at < stale_pending),
            ),
        )
    ).all()
    for resume_intake_id, job_id in retry_matches:
        try:
            result = evaluate_resume_intake_for_active_jobs(
                db, resume_intake_id, user_id, job_id=job_id, gmail_service=gmail_service
            )
            summary["evaluations_retried"] += result.get("evaluated", 0)
        except Exception:
            db.rollback()
            summary["errors"] += 1
            logger.exception("Evaluation retry failed for intake %s", resume_intake_id)

    # 3. Retry undelivered assessment invitations.
    waiting = db.execute(
        select(Candidate, Job)
        .join(Job, Job.id == Candidate.job_id)
        .where(
            Job.created_by_user_id == user_id,
            Candidate.status == "assessment_pending",
        )
    ).all()
    for candidate, job in waiting:
        if attempted_this_run(candidate.id):
            continue
        try:
            attempts = db.scalar(
                select(Assessment.delivery_attempts).where(
                    Assessment.candidate_id == candidate.id
                ).limit(1)
            )
            if attempts is not None and attempts >= settings.delivery_max_attempts:
                continue
            outcome = ensure_assessment_invitation(db, candidate, job, gmail_service=gmail_service)
            if outcome == "sent":
                summary["invitations_retried"] += 1
        except Exception:
            db.rollback()
            summary["errors"] += 1
            logger.exception("Invitation retry failed for candidate %s", candidate.id)

    # 4. Deliver offers that are still pending, and expire stale ones.
    offers = db.scalars(
        select(Offer).where(
            Offer.user_id == user_id,
            Offer.status.in_(("pending_delivery", "sent")),
        )
    ).all()
    for offer in offers:
        try:
            if expire_if_needed(db, offer):
                db.commit()
                summary["offers_expired"] += 1
                continue
            if (
                offer.status == "pending_delivery"
                and (offer.delivery_attempts or 0) < settings.delivery_max_attempts
                and deliver_offer(db, offer, gmail_service, send_email)
            ):
                summary["offers_delivered"] += 1
        except Exception:
            db.rollback()
            summary["errors"] += 1
            logger.exception("Offer recovery failed for offer %s", offer.id)

    return summary
