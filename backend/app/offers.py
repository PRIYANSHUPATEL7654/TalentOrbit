"""Candidate-facing offer response endpoints (token-based, no login)."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Job, Offer
from app.offer_service import (
    OfferActionError,
    accept_offer,
    expire_if_needed,
    get_offer_by_token,
    reject_offer,
)
from app.security import rate_limit_public


router = APIRouter(
    prefix="/api/v1/offers",
    tags=["Candidate Offers"],
    dependencies=[Depends(rate_limit_public)],
)


def _public_offer(offer: Offer, job: Job | None) -> dict:
    terms = offer.terms or {}
    return {
        "status": offer.status,
        "job_title": terms.get("job_title") or (job.title if job else None),
        "candidate_name": terms.get("candidate_name"),
        "employment_type": terms.get("employment_type"),
        "location": terms.get("location"),
        "salary_min": terms.get("salary_min"),
        "salary_max": terms.get("salary_max"),
        "salary_currency": terms.get("salary_currency"),
        "salary_period": terms.get("salary_period"),
        "additional_terms": terms.get("additional_terms"),
        "expires_at": offer.expires_at,
        "responded_at": offer.responded_at,
        "position_allocated": offer.position_allocated,
    }


@router.get("/{token}")
def get_offer(token: str, db: Session = Depends(get_db)):
    offer = get_offer_by_token(db, token)
    if offer is None:
        raise HTTPException(status_code=404, detail="Offer not found.")

    if expire_if_needed(db, offer):
        db.commit()

    return _public_offer(offer, db.get(Job, offer.job_id))


@router.post("/{token}/accept")
def accept(token: str, db: Session = Depends(get_db)):
    try:
        offer = accept_offer(db, token)
    except OfferActionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None

    return {
        "message": "Offer accepted. Welcome aboard!",
        **_public_offer(offer, db.get(Job, offer.job_id)),
    }


@router.post("/{token}/reject")
def reject(token: str, db: Session = Depends(get_db)):
    try:
        offer = reject_offer(db, token)
    except OfferActionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None

    return {
        "message": "Offer declined. Thank you for letting us know.",
        **_public_offer(offer, db.get(Job, offer.job_id)),
    }
