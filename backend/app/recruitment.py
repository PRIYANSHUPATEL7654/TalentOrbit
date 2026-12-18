
import csv
import io
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_hr
from app.email_models import GmailEmailClassification, HRNotification
from app.job_matching_service import (
    GMAIL_SEND_SCOPE,
    evaluate_resume_intake_for_active_jobs,
)
from app.models import (
    Assessment,
    Candidate,
    GmailAttachment,
    GmailConnection,
    GmailMessage,
    Job,
    JobMatch,
    Offer,
    RecruitmentApplicant,
    ResumeIntake,
    User,
)
from app.resume_parser import calculate_ats_score, parse_resume


router = APIRouter(
    prefix="/api/v1",
    tags=["Recruitment"],
)

MAX_RESUME_SIZE = 5 * 1024 * 1024

EmploymentType = Literal["full-time", "part-time", "contract", "internship", "temporary"]
SalaryPeriod = Literal["year", "month", "hour"]


def _clean_list(values: list[str] | None, max_items: int, max_length: int) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for value in values or []:
        item = " ".join(str(value).split())[:max_length]
        key = item.casefold()
        if item and key not in seen:
            seen.add(key)
            cleaned.append(item)
    if len(cleaned) > max_items:
        raise ValueError(f"A maximum of {max_items} entries is allowed.")
    return cleaned


class JobBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=2, max_length=150)
    description: str = Field(min_length=10, max_length=20000)
    required_skills: list[str] = Field(min_length=1)
    required_qualifications: list[str] = Field(default_factory=list)
    minimum_experience: float = Field(default=0, ge=0, le=50)
    location: str | None = Field(default=None, max_length=255)
    employment_type: EmploymentType = "full-time"
    salary_min: float | None = Field(default=None, ge=0)
    salary_max: float | None = Field(default=None, ge=0)
    salary_currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    salary_period: SalaryPeriod = "year"
    total_positions: int = Field(default=1, ge=1, le=1000)
    ats_min_score: float = Field(default=70, ge=0, le=100)
    assessment_pass_score: float = Field(default=70, ge=0, le=100)
    assessment_question_count: int = Field(default=45, ge=1, le=100)
    assessment_duration_minutes: int = Field(default=60, ge=5, le=300)
    assessment_max_violations: int = Field(default=3, ge=1, le=10)
    offer_terms: dict | None = None
    offer_validity_days: int = Field(default=7, ge=1, le=90)
    is_active: bool = True

    @field_validator("title", "description")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("This field cannot be blank.")
        return value

    @field_validator("location")
    @classmethod
    def _strip_location(cls, value: str | None) -> str | None:
        return value.strip() or None if value else None

    @field_validator("required_skills")
    @classmethod
    def _skills(cls, value: list[str]) -> list[str]:
        cleaned = sorted({item.lower() for item in _clean_list(value, 50, 80)})
        if not cleaned:
            raise ValueError("At least one valid required skill is necessary.")
        return cleaned

    @field_validator("required_qualifications")
    @classmethod
    def _qualifications(cls, value: list[str]) -> list[str]:
        return _clean_list(value, 30, 200)

    @field_validator("offer_terms")
    @classmethod
    def _offer_terms(cls, value: dict | None) -> dict | None:
        if value is None:
            return None
        if len(value) > 25:
            raise ValueError("Offer terms may contain at most 25 entries.")
        cleaned = {}
        for key, item in value.items():
            key = str(key).strip()[:80]
            if not key:
                continue
            if not isinstance(item, (str, int, float, bool)) and item is not None:
                raise ValueError("Offer term values must be plain text or numbers.")
            cleaned[key] = item if not isinstance(item, str) else item.strip()[:1000]
        return cleaned or None

    @model_validator(mode="after")
    def _salary_range(self):
        if (
            self.salary_min is not None
            and self.salary_max is not None
            and self.salary_min > self.salary_max
        ):
            raise ValueError("Minimum salary cannot exceed maximum salary.")
        return self


class JobCreate(JobBase):
    pass


class JobUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = Field(default=None, min_length=10, max_length=20000)
    required_skills: list[str] | None = None
    required_qualifications: list[str] | None = None
    minimum_experience: float | None = Field(default=None, ge=0, le=50)
    location: str | None = Field(default=None, max_length=255)
    employment_type: EmploymentType | None = None
    salary_min: float | None = Field(default=None, ge=0)
    salary_max: float | None = Field(default=None, ge=0)
    salary_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    salary_period: SalaryPeriod | None = None
    total_positions: int | None = Field(default=None, ge=1, le=1000)
    ats_min_score: float | None = Field(default=None, ge=0, le=100)
    assessment_pass_score: float | None = Field(default=None, ge=0, le=100)
    assessment_question_count: int | None = Field(default=None, ge=1, le=100)
    assessment_duration_minutes: int | None = Field(default=None, ge=5, le=300)
    assessment_max_violations: int | None = Field(default=None, ge=1, le=10)
    offer_terms: dict | None = None
    offer_validity_days: int | None = Field(default=None, ge=1, le=90)
    is_active: bool | None = None

    @field_validator("title", "description")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        return None if value is None else JobBase._strip(value)

    @field_validator("location")
    @classmethod
    def _strip_location(cls, value: str | None) -> str | None:
        return value.strip() or None if value else None

    @field_validator("required_skills")
    @classmethod
    def _skills(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else JobBase._skills(value)

    @field_validator("required_qualifications")
    @classmethod
    def _qualifications(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else JobBase._qualifications(value)

    @field_validator("offer_terms")
    @classmethod
    def _offer_terms(cls, value: dict | None) -> dict | None:
        return JobBase._offer_terms(value)


def serialize_job(job: Job) -> dict:
    total = job.total_positions or 0
    allocated = job.allocated_positions or 0
    return {
        "id": job.id,
        "title": job.title,
        "description": job.description,
        "required_skills": job.required_skills or [],
        "required_qualifications": job.required_qualifications or [],
        "minimum_experience": job.minimum_experience,
        "location": job.location,
        "employment_type": job.employment_type,
        "salary_min": job.salary_min,
        "salary_max": job.salary_max,
        "salary_currency": job.salary_currency,
        "salary_period": job.salary_period,
        "total_positions": total,
        "allocated_positions": allocated,
        "available_positions": max(0, total - allocated),
        "ats_min_score": job.ats_min_score,
        "assessment_pass_score": job.assessment_pass_score,
        "assessment_question_count": job.assessment_question_count,
        "assessment_duration_minutes": job.assessment_duration_minutes,
        "assessment_max_violations": job.assessment_max_violations,
        "offer_terms": job.offer_terms,
        "offer_validity_days": job.offer_validity_days,
        "is_active": job.is_active,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
    }


def _get_owned_job(db: Session, job_id: int, user: User, lock: bool = False) -> Job:
    query = select(Job).where(Job.id == job_id, Job.created_by_user_id == user.id)
    if lock:
        query = query.with_for_update()
    job = db.scalar(query)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@router.post("/jobs", status_code=201)
def create_job(
    payload: JobCreate,
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    job = Job(created_by_user_id=current_user.id, allocated_positions=0, **payload.model_dump())

    db.add(job)
    db.commit()
    db.refresh(job)

    return {
        "message": "Job created successfully.",
        "job": serialize_job(job),
    }


@router.get("/jobs")
def list_jobs(
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    jobs = db.scalars(
        select(Job)
        .where(Job.created_by_user_id == current_user.id)
        .order_by(Job.created_at.desc())
    ).all()

    return [serialize_job(job) for job in jobs]


@router.get("/jobs/{job_id}")
def get_job(
    job_id: int,
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    return serialize_job(_get_owned_job(db, job_id, current_user))


@router.patch("/jobs/{job_id}")
def update_job(
    job_id: int,
    payload: JobUpdate,
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    job = _get_owned_job(db, job_id, current_user, lock=True)
    changes = payload.model_dump(exclude_unset=True)

    if "required_skills" in changes and not changes["required_skills"]:
        raise HTTPException(status_code=422, detail="At least one required skill is necessary.")

    for field in ("title", "description", "employment_type", "salary_currency",
                  "salary_period", "total_positions", "ats_min_score",
                  "assessment_pass_score", "assessment_question_count",
                  "assessment_duration_minutes", "assessment_max_violations",
                  "offer_validity_days", "minimum_experience", "is_active"):
        if field in changes and changes[field] is None:
            raise HTTPException(status_code=422, detail=f"{field} cannot be empty.")

    new_total = changes.get("total_positions", job.total_positions)
    if new_total < (job.allocated_positions or 0):
        raise HTTPException(
            status_code=409,
            detail=(
                f"Total positions cannot be lower than the {job.allocated_positions} "
                "position(s) already allocated."
            ),
        )

    salary_min = changes.get("salary_min", job.salary_min)
    salary_max = changes.get("salary_max", job.salary_max)
    if salary_min is not None and salary_max is not None and salary_min > salary_max:
        raise HTTPException(status_code=422, detail="Minimum salary cannot exceed maximum salary.")

    for field, value in changes.items():
        setattr(job, field, value)

    job.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(job)

    if "is_active" in changes and len(changes) == 1:
        message = "Job reopened successfully." if job.is_active else "Job closed successfully."
    else:
        message = "Job updated successfully."

    return {"message": message, "job": serialize_job(job)}


@router.delete("/jobs/{job_id}")
def delete_job(
    job_id: int,
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    """Delete a job only when it has no recruitment history."""

    job = _get_owned_job(db, job_id, current_user, lock=True)

    has_history = any(
        db.scalar(select(func.count()).select_from(model).where(model.job_id == job.id))
        for model in (Candidate, JobMatch, Assessment, Offer)
    )
    if has_history:
        raise HTTPException(
            status_code=409,
            detail=(
                "This job already has applications or recruitment records. "
                "Close the opening instead of deleting it to preserve history."
            ),
        )

    db.delete(job)
    db.commit()
    return {"message": "Job deleted successfully.", "job_id": job_id}


@router.post(
    "/jobs/{job_id}/candidates",
    status_code=201,
)
async def upload_candidate_resume(
    job_id: int,
    resume: UploadFile = File(...),
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    job = db.scalar(
        select(Job).where(
            Job.id == job_id,
            Job.created_by_user_id == current_user.id,
        )
    )

    if job is None or not job.is_active:
        raise HTTPException(
            status_code=404,
            detail="Active job not found.",
        )

    filename = Path(resume.filename or "").name
    extension = Path(filename).suffix.lower()

    if extension not in {".pdf", ".docx"}:
        raise HTTPException(
            status_code=415,
            detail="Only PDF and DOCX resumes are supported.",
        )

    content = await resume.read(MAX_RESUME_SIZE + 1)

    if not content:
        raise HTTPException(
            status_code=400,
            detail="The uploaded resume is empty.",
        )

    if len(content) > MAX_RESUME_SIZE:
        raise HTTPException(
            status_code=413,
            detail="Resume size must not exceed 5 MB.",
        )

    if extension == ".pdf" and not content.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=400,
            detail="The uploaded file is not a valid PDF.",
        )

    if extension == ".docx" and not content.startswith(b"PK"):
        raise HTTPException(
            status_code=400,
            detail="The uploaded file is not a valid DOCX document.",
        )

    try:
        extracted = parse_resume(filename, content)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from None
    except Exception:
        logging.exception("Resume parsing failed")
        raise HTTPException(
            status_code=422,
            detail="Unable to read this resume. Please check the file.",
        ) from None

    if not extracted["email"]:
        raise HTTPException(
            status_code=422,
            detail="No valid email address was found in the resume.",
        )

    existing_candidate = db.scalar(
        select(Candidate).where(
            Candidate.job_id == job_id,
            Candidate.email == extracted["email"],
        )
    )

    if existing_candidate:
        raise HTTPException(
            status_code=409,
            detail="This candidate has already applied for this job.",
        )

    evaluation = calculate_ats_score(
        candidate_skills=extracted["skills"],
        candidate_experience=extracted["experience_years"],
        required_skills=job.required_skills,
        minimum_experience=job.minimum_experience,
    )

    candidate = Candidate(
        job_id=job.id,
        full_name=extracted["full_name"],
        email=extracted["email"],
        phone=extracted["phone"],
        skills=extracted["skills"],
        experience_years=extracted["experience_years"],
        education=extracted["education"],
        resume_filename=filename,
        ats_score=evaluation["ats_score"],
        matched_skills=evaluation["matched_skills"],
        missing_skills=evaluation["missing_skills"],
        status=evaluation["status"],
    )

    try:
        db.add(candidate)
        db.commit()
        db.refresh(candidate)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="This candidate has already applied for this job.",
        ) from None

    return {
        "message": "Resume processed and candidate saved successfully.",
        "candidate": {
            "id": candidate.id,
            "job_id": candidate.job_id,
            "full_name": candidate.full_name,
            "email": candidate.email,
            "phone": candidate.phone,
            "skills": candidate.skills,
            "experience_years": candidate.experience_years,
            "education": candidate.education,
            "resume_filename": candidate.resume_filename,
            "ats_score": candidate.ats_score,
            "matched_skills": candidate.matched_skills,
            "missing_skills": candidate.missing_skills,
            "status": candidate.status,
        },
    }


@router.get("/jobs/{job_id}/candidates")
def list_candidates(
    job_id: int,
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    job = db.scalar(
        select(Job).where(
            Job.id == job_id,
            Job.created_by_user_id == current_user.id,
        )
    )

    if job is None:
        raise HTTPException(
            status_code=404,
            detail="Job not found.",
        )

    candidates = db.scalars(
        select(Candidate)
        .where(Candidate.job_id == job_id)
        .order_by(Candidate.ats_score.desc())
    ).all()

    return [
        {
            "id": candidate.id,
            "job_id": candidate.job_id,
            "full_name": candidate.full_name,
            "email": candidate.email,
            "phone": candidate.phone,
            "skills": candidate.skills,
            "experience_years": candidate.experience_years,
            "education": candidate.education,
            "resume_filename": candidate.resume_filename,
            "ats_score": candidate.ats_score,
            "matched_skills": candidate.matched_skills,
            "missing_skills": candidate.missing_skills,
            "status": candidate.status,
            "created_at": candidate.created_at,
        }
        for candidate in candidates
    ]


@router.get("/resume-intakes")
def list_resume_intakes(
    limit: int = 50,
    offset: int = 0,
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    limit = max(1, min(limit, 100))
    offset = max(0, offset)

    intakes = db.scalars(
        select(ResumeIntake)
        .join(
            GmailAttachment,
            GmailAttachment.id == ResumeIntake.gmail_attachment_id,
        )
        .join(
            GmailMessage,
            GmailMessage.id == GmailAttachment.gmail_message_id,
        )
        .join(
            GmailEmailClassification,
            GmailEmailClassification.gmail_message_record_id
            == GmailMessage.id,
        )
        .where(
            ResumeIntake.user_id == current_user.id,
            GmailMessage.user_id == current_user.id,
            GmailEmailClassification.user_id == current_user.id,
            GmailEmailClassification.email_category == "candidate_application",
        )
        .order_by(ResumeIntake.created_at.desc())
        .offset(offset)
        .limit(limit)
    ).all()

    return [
        {
            "id": intake.id,
            "full_name": intake.full_name,
            "email": intake.email,
            "phone": intake.phone,
            "skills": intake.skills or [],
            "experience_years": intake.experience_years,
            "education": intake.education,
            "requested_role": intake.requested_role,
            "processing_status": intake.processing_status,
            "processing_error": intake.processing_error,
            "created_at": intake.created_at,
            "updated_at": intake.updated_at,
        }
        for intake in intakes
    ]


@router.get("/jobs/{job_id}/matches")
def list_job_matches(
    job_id: int,
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    job = db.scalar(
        select(Job).where(
            Job.id == job_id,
            Job.created_by_user_id == current_user.id,
        )
    )

    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    rows = db.execute(
        select(JobMatch, ResumeIntake)
        .join(ResumeIntake, ResumeIntake.id == JobMatch.resume_intake_id)
        .where(
            JobMatch.job_id == job_id,
            JobMatch.user_id == current_user.id,
        )
        .order_by(JobMatch.created_at.desc())
    ).all()

    return {
        "job": {
            "id": job.id,
            "title": job.title,
            "is_active": job.is_active,
        },
        "total_matches": len(rows),
        "matches": [
            {
                "id": match.id,
                "candidate_name": intake.full_name,
                "candidate_email": intake.email,
                "ats_score": match.ats_score,
                "role_suitability_score": match.role_suitability_score,
                "status": match.status,
                "error_message": match.error_message,
                "created_at": match.created_at,
                "updated_at": match.updated_at,
            }
            for match, intake in rows
        ],
    }


@router.get("/job-matches/{match_id}")
def get_job_match_detail(
    match_id: int,
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    row = db.execute(
        select(JobMatch, ResumeIntake, Job)
        .join(ResumeIntake, ResumeIntake.id == JobMatch.resume_intake_id)
        .join(Job, Job.id == JobMatch.job_id)
        .where(
            JobMatch.id == match_id,
            JobMatch.user_id == current_user.id,
            Job.created_by_user_id == current_user.id,
        )
    ).first()

    if row is None:
        raise HTTPException(status_code=404, detail="Job match not found.")

    match, intake, job = row

    return {
        "candidate": {
            "id": intake.id,
            "full_name": intake.full_name,
            "email": intake.email,
            "phone": intake.phone,
            "skills": intake.skills or [],
            "experience_years": intake.experience_years,
            "education": intake.education,
        },
        "job": {
            "id": job.id,
            "title": job.title,
            "description": job.description,
            "required_skills": job.required_skills or [],
            "minimum_experience": job.minimum_experience,
        },
        "match": {
            "id": match.id,
            "ats_score": match.ats_score,
            "role_suitability_score": match.role_suitability_score,
            "status": match.status,
            "error_message": match.error_message,
            "created_at": match.created_at,
            "updated_at": match.updated_at,
        },
        "evaluation": match.evaluation_data or {},
    }


@router.post("/job-matches/{match_id}/retry")
def retry_job_match(
    match_id: int,
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    row = db.execute(
        select(JobMatch, ResumeIntake, Job)
        .join(ResumeIntake, ResumeIntake.id == JobMatch.resume_intake_id)
        .join(Job, Job.id == JobMatch.job_id)
        .where(
            JobMatch.id == match_id,
            JobMatch.user_id == current_user.id,
            Job.created_by_user_id == current_user.id,
        )
    ).first()

    if row is None:
        raise HTTPException(status_code=404, detail="Job match not found.")

    match, intake, job = row

    if match.status == "completed":
        raise HTTPException(
            status_code=409,
            detail="A completed evaluation cannot be retried.",
        )

    if not job.is_active:
        raise HTTPException(
            status_code=409,
            detail="A match for a closed job cannot be retried.",
        )

    try:
        result = evaluate_resume_intake_for_active_jobs(
            db=db,
            resume_intake_id=intake.id,
            user_id=current_user.id,
            job_id=job.id,
        )
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except Exception:
        db.rollback()
        logging.exception("Job match retry failed for match_id=%s", match_id)
        raise HTTPException(
            status_code=500,
            detail="The evaluation retry could not be completed.",
        ) from None

    return {
        "id": match.id,
        "status": match.status,
        "ats_score": match.ats_score,
        "role_suitability_score": match.role_suitability_score,
        "evaluated": result.get("evaluated", 0),
        "failed": result.get("failed", 0),
        "skipped": result.get("skipped", 0),
    }


# ---------------------------------------------------------------------------
# Candidate pipeline, offers, dashboard and reports (read-only for HR)
# ---------------------------------------------------------------------------


def _latest_by_candidate(db: Session, model, candidate_ids: list[int]) -> dict:
    if not candidate_ids:
        return {}
    rows = db.scalars(
        select(model)
        .where(model.candidate_id.in_(candidate_ids))
        .order_by(model.id)
    ).all()
    return {row.candidate_id: row for row in rows}


def _pipeline_rows(
    db: Session,
    user: User,
    job_id: int | None = None,
    status: str | None = None,
) -> list[dict]:
    query = (
        select(Candidate, Job)
        .join(Job, Job.id == Candidate.job_id)
        .where(Job.created_by_user_id == user.id)
    )
    if job_id is not None:
        query = query.where(Job.id == job_id)
    if status:
        query = query.where(Candidate.status == status)

    rows = db.execute(
        query.order_by(Candidate.ats_score.desc(), Candidate.id)
    ).all()

    candidate_ids = [candidate.id for candidate, _ in rows]
    assessments = _latest_by_candidate(db, Assessment, candidate_ids)
    offers = _latest_by_candidate(db, Offer, candidate_ids)

    result = []
    for candidate, job in rows:
        assessment = assessments.get(candidate.id)
        offer = offers.get(candidate.id)
        result.append({
            "candidate_id": candidate.id,
            "job_id": job.id,
            "job_title": job.title,
            "full_name": candidate.full_name,
            "email": candidate.email,
            "phone": candidate.phone,
            "experience_years": candidate.experience_years,
            "skills": candidate.skills or [],
            "ats_score": candidate.ats_score,
            "ats_min_score": job.ats_min_score,
            "matched_skills": candidate.matched_skills or [],
            "missing_skills": candidate.missing_skills or [],
            "status": candidate.status,
            "assessment_status": assessment.status if assessment else None,
            "assessment_score": assessment.score if assessment else None,
            "assessment_passed": assessment.passed if assessment else None,
            "assessment_violations": assessment.violation_count if assessment else None,
            "assessment_submitted_at": assessment.submitted_at if assessment else None,
            "offer_status": offer.status if offer else None,
            "offer_expires_at": offer.expires_at if offer else None,
            "position_allocated": bool(offer.position_allocated) if offer else False,
            "created_at": candidate.created_at,
            "updated_at": candidate.updated_at,
        })
    return result


@router.get("/candidates")
def list_pipeline_candidates(
    job_id: int | None = None,
    status: str | None = Query(default=None, max_length=40),
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    """Read-only candidate pipeline across the HR user's jobs."""

    if job_id is not None:
        _get_owned_job(db, job_id, current_user)
    return _pipeline_rows(db, current_user, job_id, status)


@router.get("/offers")
def list_offers(
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(Offer, Candidate, Job)
        .join(Candidate, Candidate.id == Offer.candidate_id)
        .join(Job, Job.id == Offer.job_id)
        .where(Job.created_by_user_id == current_user.id)
        .order_by(Offer.created_at.desc())
    ).all()

    return [
        {
            "id": offer.id,
            "candidate_name": candidate.full_name,
            "candidate_email": candidate.email,
            "job_id": job.id,
            "job_title": job.title,
            "status": offer.status,
            "delivery_attempts": offer.delivery_attempts,
            "last_delivery_error": offer.last_delivery_error,
            "sent_at": offer.sent_at,
            "expires_at": offer.expires_at,
            "responded_at": offer.responded_at,
            "position_allocated": offer.position_allocated,
            "created_at": offer.created_at,
        }
        for offer, candidate, job in rows
    ]


def _status_counts(db: Session, model, user_id: int) -> dict[str, int]:
    rows = db.execute(
        select(model.status, func.count())
        .join(Job, Job.id == model.job_id)
        .where(Job.created_by_user_id == user_id)
        .group_by(model.status)
    ).all()
    return {status: int(count) for status, count in rows}


def _rate(numerator: int, denominator: int) -> float | None:
    if not denominator:
        return None
    return round(numerator * 100 / denominator, 1)


def build_dashboard_summary(db: Session, user: User) -> dict:
    def count(query) -> int:
        return int(db.scalar(query) or 0)

    jobs = db.scalars(select(Job).where(Job.created_by_user_id == user.id)).all()
    jobs_total = len(jobs)
    jobs_active = sum(1 for job in jobs if job.is_active)
    total_positions = sum(job.total_positions or 0 for job in jobs)
    allocated_positions = sum(job.allocated_positions or 0 for job in jobs)
    open_positions = sum(
        max(0, (job.total_positions or 0) - (job.allocated_positions or 0))
        for job in jobs
        if job.is_active
    )

    unique_applicants = count(
        select(func.count()).select_from(RecruitmentApplicant).where(
            RecruitmentApplicant.user_id == user.id
        )
    )
    resume_versions = count(
        select(func.count()).select_from(ResumeIntake).where(
            ResumeIntake.user_id == user.id,
            ResumeIntake.processing_status == "extracted",
        )
    )
    extraction_failed = count(
        select(func.count()).select_from(ResumeIntake).where(
            ResumeIntake.user_id == user.id,
            ResumeIntake.processing_status == "failed",
        )
    )
    duplicates_ignored = count(
        select(func.count())
        .select_from(GmailAttachment)
        .join(GmailMessage, GmailMessage.id == GmailAttachment.gmail_message_id)
        .where(
            GmailMessage.user_id == user.id,
            GmailAttachment.processing_status == "duplicate",
        )
    )

    match_rows = db.execute(
        select(JobMatch.status, func.count())
        .where(JobMatch.user_id == user.id)
        .group_by(JobMatch.status)
    ).all()
    matching = {status: int(value) for status, value in match_rows}

    ats_qualified = count(
        select(func.count())
        .select_from(JobMatch)
        .join(Job, Job.id == JobMatch.job_id)
        .where(
            JobMatch.user_id == user.id,
            JobMatch.status == "completed",
            JobMatch.ats_score >= Job.ats_min_score,
        )
    )

    candidate_status = _status_counts(db, Candidate, user.id)
    assessment_status = _status_counts(db, Assessment, user.id)
    offer_status = _status_counts(db, Offer, user.id)

    assessment_base = (
        select(func.count())
        .select_from(Assessment)
        .join(Job, Job.id == Assessment.job_id)
        .where(Job.created_by_user_id == user.id)
    )
    assessments_passed = count(assessment_base.where(Assessment.passed.is_(True)))
    assessments_failed = count(assessment_base.where(Assessment.passed.is_(False)))

    invited = sum(v for k, v in assessment_status.items() if k != "created")
    completed = sum(
        assessment_status.get(k, 0) for k in ("submitted", "expired", "terminated")
    )
    offers_total = sum(offer_status.values())
    offers_delivered = offers_total - offer_status.get("pending_delivery", 0)
    offers_accepted = offer_status.get("accepted", 0)
    evaluated = matching.get("completed", 0)

    connection = db.scalar(
        select(GmailConnection).where(GmailConnection.user_id == user.id)
    )
    message_rows = db.execute(
        select(GmailMessage.status, func.count())
        .where(GmailMessage.user_id == user.id)
        .group_by(GmailMessage.status)
    ).all()
    messages = {status: int(value) for status, value in message_rows}
    unread_notifications = count(
        select(func.count()).select_from(HRNotification).where(
            HRNotification.user_id == user.id,
            HRNotification.is_read.is_(False),
        )
    )

    return {
        "generated_at": datetime.now(timezone.utc),
        "jobs": {
            "total": jobs_total,
            "active": jobs_active,
            "closed": jobs_total - jobs_active,
        },
        "positions": {
            "total": total_positions,
            "allocated": allocated_positions,
            "available": open_positions,
        },
        "applicants": {
            "unique": unique_applicants,
            "resume_versions": resume_versions,
            "extraction_failed": extraction_failed,
            "duplicates_ignored": duplicates_ignored,
        },
        "matching": {
            "pending": matching.get("pending", 0),
            "completed": evaluated,
            "failed": matching.get("failed", 0),
            "ats_qualified": ats_qualified,
        },
        "candidates": {
            "total": sum(candidate_status.values()),
            "by_status": candidate_status,
            "assessment_pending": candidate_status.get("assessment_pending", 0),
            "hired": candidate_status.get("hired", 0),
        },
        "assessments": {
            "by_status": assessment_status,
            "invited": invited,
            "sent": assessment_status.get("sent", 0),
            "in_progress": assessment_status.get("started", 0),
            "completed": completed,
            "passed": assessments_passed,
            "failed": assessments_failed,
            "terminated": assessment_status.get("terminated", 0),
            "awaiting_delivery": assessment_status.get("created", 0),
        },
        "offers": {
            "by_status": offer_status,
            "total": offers_total,
            "pending_delivery": offer_status.get("pending_delivery", 0),
            "pending_response": offer_status.get("sent", 0),
            "accepted": offers_accepted,
            "rejected": offer_status.get("rejected", 0),
            "expired": offer_status.get("expired", 0),
            "position_unavailable": offer_status.get("position_unavailable", 0),
        },
        "conversion": {
            "ats_qualification_rate": _rate(ats_qualified, evaluated),
            "assessment_completion_rate": _rate(completed, invited),
            "assessment_pass_rate": _rate(assessments_passed, completed),
            "offer_acceptance_rate": _rate(offers_accepted, offers_delivered),
            "application_to_hire_rate": _rate(offers_accepted, resume_versions),
        },
        "gmail": {
            "connected": connection is not None,
            "gmail_address": connection.gmail_address if connection else None,
            "connected_at": connection.connected_at if connection else None,
            "can_send": bool(connection and GMAIL_SEND_SCOPE in (connection.scopes or [])),
            "activation_cutoff": connection.recruitment_sync_started_at if connection else None,
            "last_sync_started_at": connection.last_sync_started_at if connection else None,
            "last_sync_completed_at": connection.last_sync_completed_at if connection else None,
            "last_sync_status": connection.last_sync_status if connection else None,
            "last_sync_error": connection.last_sync_error if connection else None,
            "last_sync_stats": connection.last_sync_stats if connection else None,
            "messages": sum(messages.values()),
            "messages_failed": messages.get("failed", 0),
            "messages_pending": messages.get("pending", 0),
            "unread_notifications": unread_notifications,
        },
    }


@router.get("/dashboard/summary")
def dashboard_summary(
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    return build_dashboard_summary(db, current_user)


def _job_statistics(db: Session, user: User) -> list[dict]:
    jobs = db.scalars(
        select(Job).where(Job.created_by_user_id == user.id).order_by(Job.created_at.desc())
    ).all()
    stats = []
    for job in jobs:
        def count(model, *conditions) -> int:
            return int(
                db.scalar(
                    select(func.count()).select_from(model).where(model.job_id == job.id, *conditions)
                )
                or 0
            )

        evaluated = count(JobMatch, JobMatch.status == "completed")
        qualified = count(
            JobMatch,
            JobMatch.status == "completed",
            JobMatch.ats_score >= job.ats_min_score,
        )
        average_ats = db.scalar(
            select(func.avg(JobMatch.ats_score)).where(
                JobMatch.job_id == job.id, JobMatch.status == "completed"
            )
        )
        stats.append({
            "job_id": job.id,
            "job_title": job.title,
            "is_active": job.is_active,
            "total_positions": job.total_positions,
            "allocated_positions": job.allocated_positions,
            "available_positions": max(0, job.total_positions - job.allocated_positions),
            "applications_evaluated": evaluated,
            "average_ats_score": round(float(average_ats), 1) if average_ats is not None else None,
            "ats_qualified": qualified,
            "assessments_invited": count(Assessment, Assessment.status != "created"),
            "assessments_completed": count(
                Assessment, Assessment.status.in_(("submitted", "expired", "terminated"))
            ),
            "assessments_passed": count(Assessment, Assessment.passed.is_(True)),
            "assessments_terminated": count(Assessment, Assessment.status == "terminated"),
            "offers_sent": count(Offer, Offer.status != "pending_delivery"),
            "offers_accepted": count(Offer, Offer.status == "accepted"),
            "offers_rejected": count(Offer, Offer.status == "rejected"),
            "offers_expired": count(Offer, Offer.status == "expired"),
        })
    return stats


@router.get("/reports/jobs")
def job_report(
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    return _job_statistics(db, current_user)


def _csv_safe(value) -> str:
    """Render a cell and neutralize spreadsheet formula injection."""

    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = "; ".join(str(item) for item in value)
    elif isinstance(value, datetime):
        value = value.isoformat()
    text = str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        text = "'" + text
    return text


def _csv_response(filename: str, rows: list[dict], columns: list[str]) -> Response:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_csv_safe(row.get(column)) for column in columns])
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return Response(
        content="\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="talentorbit-{filename}-{stamp}.csv"',
            "Cache-Control": "no-store",
        },
    )


REPORT_COLUMNS = {
    "jobs": [
        "job_id", "job_title", "is_active", "total_positions", "allocated_positions",
        "available_positions", "applications_evaluated", "average_ats_score",
        "ats_qualified", "assessments_invited", "assessments_completed",
        "assessments_passed", "assessments_terminated", "offers_sent",
        "offers_accepted", "offers_rejected", "offers_expired",
    ],
    "pipeline": [
        "candidate_id", "job_id", "job_title", "full_name", "email", "phone",
        "experience_years", "ats_score", "ats_min_score", "matched_skills",
        "missing_skills", "status", "assessment_status", "assessment_score",
        "assessment_passed", "assessment_violations", "assessment_submitted_at",
        "offer_status", "offer_expires_at", "position_allocated", "created_at",
    ],
    "offers": [
        "id", "job_id", "job_title", "candidate_name", "candidate_email", "status",
        "delivery_attempts", "sent_at", "expires_at", "responded_at",
        "position_allocated", "created_at",
    ],
}


@router.get("/reports/{report_name}.csv")
def download_report(
    report_name: Literal["jobs", "pipeline", "offers"],
    job_id: int | None = None,
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    """Download HR-owned recruitment data as CSV."""

    if report_name == "jobs":
        rows = _job_statistics(db, current_user)
    elif report_name == "pipeline":
        if job_id is not None:
            _get_owned_job(db, job_id, current_user)
        rows = _pipeline_rows(db, current_user, job_id)
    else:
        rows = list_offers(current_user=current_user, db=db)

    return _csv_response(report_name, rows, REPORT_COLUMNS[report_name])
