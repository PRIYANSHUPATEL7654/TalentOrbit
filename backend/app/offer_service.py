"""
Offer lifecycle and concurrency-safe position allocation.

Offer statuses
--------------
pending_delivery     Offer exists; email not yet delivered (retried later).
sent                 Delivered; candidate may accept or reject until expiry.
accepted             Candidate accepted AND a position was allocated.
rejected             Candidate declined.
expired              Validity period elapsed before a response.
position_unavailable Candidate accepted, but every position was already filled.

Positions are allocated only when an offer is accepted, inside one database
transaction that:
  1. locks the offer row (SELECT ... FOR UPDATE on PostgreSQL),
  2. moves the offer from 'sent' to 'accepted' only if it is still 'sent',
  3. increments jobs.allocated_positions with a conditional UPDATE
     (WHERE allocated_positions < total_positions).
PostgreSQL re-evaluates the WHERE clause after a concurrent writer commits,
so simultaneous acceptances can never allocate more than total_positions; the
jobs CHECK constraint is a second line of defence.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.assessment_service import hash_token, new_token
from app.config import settings
from app.models import Assessment, Candidate, Job, Offer


logger = logging.getLogger(__name__)

OPEN_OFFER_STATUSES = {"pending_delivery", "sent"}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def build_offer_terms(job: Job, candidate: Candidate) -> dict:
    terms = {
        "job_title": job.title,
        "candidate_name": candidate.full_name,
        "employment_type": job.employment_type,
        "location": job.location,
        "salary_min": job.salary_min,
        "salary_max": job.salary_max,
        "salary_currency": job.salary_currency,
        "salary_period": job.salary_period,
        "validity_days": job.offer_validity_days,
    }
    if isinstance(job.offer_terms, dict):
        terms["additional_terms"] = job.offer_terms
    return terms


def create_offer_for_candidate(
    db: Session,
    candidate: Candidate,
    job: Job,
    assessment: Assessment | None,
) -> Offer | None:
    """
    Create the single offer for a candidate who passed the assessment.

    Idempotent: returns the existing offer if one exists. Returns None (and
    marks the candidate 'no_vacancy') when the job has no open positions.
    The caller commits.
    """

    existing = db.scalar(select(Offer).where(Offer.candidate_id == candidate.id))
    if existing is not None:
        return existing

    if not job.is_active or (job.allocated_positions or 0) >= (job.total_positions or 0):
        candidate.status = "no_vacancy"
        return None

    _, token_hash = new_token()
    offer = Offer(
        candidate_id=candidate.id,
        job_id=job.id,
        assessment_id=assessment.id if assessment is not None else None,
        user_id=job.created_by_user_id,
        token_hash=token_hash,
        status="pending_delivery",
        terms=build_offer_terms(job, candidate),
        expires_at=utc_now() + timedelta(days=max(1, job.offer_validity_days or 7)),
        delivery_attempts=0,
        position_allocated=False,
    )
    db.add(offer)
    candidate.status = "offer_pending"
    return offer


def _format_salary(terms: dict) -> str:
    low, high = terms.get("salary_min"), terms.get("salary_max")
    currency = terms.get("salary_currency") or ""
    period = terms.get("salary_period") or "year"
    if low is None and high is None:
        return "As discussed"
    if low is not None and high is not None and low != high:
        return f"{currency} {low:,.0f} - {high:,.0f} per {period}"
    value = low if low is not None else high
    return f"{currency} {value:,.0f} per {period}"


def deliver_offer(db: Session, offer: Offer, gmail_service, send_email_func) -> bool:
    """
    Deliver an offer email. On failure the offer is kept as pending_delivery
    and retried later; it is never deleted or duplicated.
    """

    if offer.status != "pending_delivery":
        return offer.status == "sent"

    candidate = db.get(Candidate, offer.candidate_id)
    job = db.get(Job, offer.job_id)
    if candidate is None or job is None or not candidate.email:
        return False

    if gmail_service is None:
        offer.last_delivery_error = "Gmail send permission unavailable."
        db.commit()
        return False

    # The previous token was never delivered, so it is safe to rotate it.
    raw_token, token_hash = new_token()
    offer.token_hash = token_hash
    offer.delivery_attempts = (offer.delivery_attempts or 0) + 1
    db.commit()

    terms = offer.terms or {}
    offer_url = f"{settings.frontend_url.rstrip('/')}/offer/{raw_token}"
    validity = max(1, int(terms.get("validity_days") or job.offer_validity_days or 7))

    body = (
        f"Hello {candidate.full_name or 'Candidate'},\n\n"
        f"Congratulations! Following your successful assessment, we are pleased "
        f"to offer you the position of {job.title}.\n\n"
        f"Employment type: {terms.get('employment_type') or job.employment_type}\n"
        f"Location: {terms.get('location') or 'To be confirmed'}\n"
        f"Compensation: {_format_salary(terms)}\n\n"
        f"Review and respond to your offer here:\n{offer_url}\n\n"
        f"This offer is valid for {validity} day(s). "
        "A position is reserved only when you accept the offer, and positions "
        "are limited.\n\n"
        "Best regards,\nRecruitment Team"
    )

    try:
        send_email_func(
            gmail_service=gmail_service,
            recipient=candidate.email,
            subject=f"Offer of Employment - {job.title}",
            body=body,
        )
    except Exception as exc:
        db.rollback()
        offer = db.get(Offer, offer.id)
        offer.last_delivery_error = type(exc).__name__
        db.commit()
        logger.exception("Offer delivery failed for offer_id=%s", offer.id)
        return False

    now = utc_now()
    offer.status = "sent"
    offer.sent_at = now
    offer.expires_at = now + timedelta(days=validity)
    offer.last_delivery_error = None
    candidate.status = "offer_sent"
    db.commit()
    return True


def get_offer_by_token(db: Session, token: str, lock: bool = False) -> Offer | None:
    if not token or len(token) > 256:
        return None
    query = select(Offer).where(Offer.token_hash == hash_token(token))
    if lock:
        query = query.with_for_update()
    return db.scalar(query.execution_options(populate_existing=True))


def expire_if_needed(db: Session, offer: Offer) -> bool:
    """Mark an open offer expired once its validity has elapsed."""

    if offer.status in OPEN_OFFER_STATUSES and ensure_utc(offer.expires_at) <= utc_now():
        offer.status = "expired"
        candidate = db.get(Candidate, offer.candidate_id)
        if candidate is not None:
            candidate.status = "offer_expired"
        return True
    return False


class OfferActionError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def accept_offer(db: Session, token: str) -> Offer:
    """Accept an offer and allocate a position atomically."""

    offer = get_offer_by_token(db, token, lock=True)
    if offer is None:
        raise OfferActionError(404, "Offer not found.")

    if expire_if_needed(db, offer):
        db.commit()
        raise OfferActionError(409, "This offer has expired.")

    if offer.status == "accepted":
        # Idempotent: a repeated acceptance never allocates a second position.
        db.rollback()
        return offer

    if offer.status != "sent":
        db.rollback()
        raise OfferActionError(409, "This offer can no longer be accepted.")

    now = utc_now()

    # Conditional transition guards against concurrent duplicate requests even
    # on databases without row locking.
    transitioned = db.execute(
        update(Offer)
        .where(Offer.id == offer.id, Offer.status == "sent")
        .values(status="accepting")
        .execution_options(synchronize_session=False)
    ).rowcount
    if transitioned != 1:
        db.rollback()
        raise OfferActionError(409, "This offer is already being processed.")

    allocated = db.execute(
        update(Job)
        .where(
            Job.id == offer.job_id,
            Job.allocated_positions < Job.total_positions,
        )
        .values(allocated_positions=Job.allocated_positions + 1)
        .execution_options(synchronize_session=False)
    ).rowcount

    candidate = db.get(Candidate, offer.candidate_id)

    if allocated != 1:
        db.execute(
            update(Offer)
            .where(Offer.id == offer.id)
            .values(status="position_unavailable", responded_at=now)
            .execution_options(synchronize_session=False)
        )
        if candidate is not None:
            candidate.status = "position_unavailable"
        db.commit()
        raise OfferActionError(
            409,
            "We're sorry, all positions for this role have already been filled.",
        )

    db.execute(
        update(Offer)
        .where(Offer.id == offer.id)
        .values(status="accepted", responded_at=now, position_allocated=True)
        .execution_options(synchronize_session=False)
    )
    if candidate is not None:
        candidate.status = "hired"
    db.commit()

    return db.get(Offer, offer.id, populate_existing=True)


def reject_offer(db: Session, token: str) -> Offer:
    offer = get_offer_by_token(db, token, lock=True)
    if offer is None:
        raise OfferActionError(404, "Offer not found.")

    if expire_if_needed(db, offer):
        db.commit()
        raise OfferActionError(409, "This offer has expired.")

    if offer.status == "rejected":
        db.rollback()
        return offer

    if offer.status != "sent":
        db.rollback()
        raise OfferActionError(409, "This offer can no longer be declined.")

    offer.status = "rejected"
    offer.responded_at = utc_now()
    candidate = db.get(Candidate, offer.candidate_id)
    if candidate is not None:
        candidate.status = "offer_rejected"
    db.commit()
    return offer
