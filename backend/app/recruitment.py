
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_hr
from app.models import Candidate, Job, User
from app.resume_parser import calculate_ats_score, parse_resume


router = APIRouter(
    prefix="/api/v1",
    tags=["Recruitment"],
)

MAX_RESUME_SIZE = 5 * 1024 * 1024


class JobCreate(BaseModel):
    title: str = Field(min_length=2, max_length=150)
    description: str = Field(min_length=10)
    required_skills: list[str] = Field(min_length=1)
    minimum_experience: float = Field(default=0, ge=0)


@router.post("/jobs", status_code=201)
def create_job(
    payload: JobCreate,
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    skills = sorted({
        skill.strip().lower()
        for skill in payload.required_skills
        if skill.strip()
    })

    if not skills:
        raise HTTPException(
            status_code=422,
            detail="At least one valid required skill is necessary.",
        )

    job = Job(
        created_by_user_id=current_user.id,
        title=payload.title.strip(),
        description=payload.description.strip(),
        required_skills=skills,
        minimum_experience=payload.minimum_experience,
        is_active=True,
    )

    db.add(job)
    db.commit()
    db.refresh(job)

    return {
        "message": "Job created successfully.",
        "job": {
            "id": job.id,
            "title": job.title,
            "description": job.description,
            "required_skills": job.required_skills,
            "minimum_experience": job.minimum_experience,
            "is_active": job.is_active,
            "created_at": job.created_at,
        },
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

    return [
        {
            "id": job.id,
            "title": job.title,
            "description": job.description,
            "required_skills": job.required_skills,
            "minimum_experience": job.minimum_experience,
            "is_active": job.is_active,
            "created_at": job.created_at,
        }
        for job in jobs
    ]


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
