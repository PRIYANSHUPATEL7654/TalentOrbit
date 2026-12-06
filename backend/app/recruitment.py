
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_hr
from app.models import Candidate, Job, User, Assessment, GmailConnection, GmailMessage, GmailAttachment, ResumeIntake, RecruitmentApplicant, JobMatch
from app.resume_parser import calculate_ats_score, parse_resume
from app.email_models import HRNotification, GmailEmailClassification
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


# ---------------------------------------------------------------------------
# Autonomous recruitment: resume intake, matching, evaluation and dashboard
# ---------------------------------------------------------------------------

from app.job_matching_service import evaluate_resume_intake_for_active_jobs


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


@router.get("/dashboard/summary")
def dashboard_summary(
    current_user: User = Depends(require_hr),
    db: Session = Depends(get_db),
):
    gmail_connection = db.scalar(
        select(GmailConnection).where(
            GmailConnection.user_id == current_user.id
        )
    )

    def count(query):
        return int(db.scalar(query) or 0)

    jobs_total = count(
        select(func.count()).select_from(Job).where(
            Job.created_by_user_id == current_user.id
        )
    )
    jobs_active = count(
        select(func.count()).select_from(Job).where(
            Job.created_by_user_id == current_user.id,
            Job.is_active.is_(True),
        )
    )
    unique_applicants = count(
        select(func.count()).select_from(RecruitmentApplicant).where(
            RecruitmentApplicant.user_id == current_user.id
        )
    )
    resume_versions = count(
        select(func.count()).select_from(ResumeIntake).where(
            ResumeIntake.user_id == current_user.id
        )
    )
    candidates_total = count(
        select(func.count()).select_from(Candidate).join(
            Job, Job.id == Candidate.job_id
        ).where(Job.created_by_user_id == current_user.id)
    )
    matching_completed = count(
        select(func.count()).select_from(JobMatch).where(
            JobMatch.user_id == current_user.id,
            JobMatch.status == "completed",
        )
    )
    matching_failed = count(
        select(func.count()).select_from(JobMatch).where(
            JobMatch.user_id == current_user.id,
            JobMatch.status == "failed",
        )
    )
    assessment_query = (
        select(func.count())
        .select_from(Assessment)
        .join(Job, Job.id == Assessment.job_id)
        .where(Job.created_by_user_id == current_user.id)
    )
    assessment_pending = count(
        assessment_query.where(
            Assessment.status.in_(("pending", "sent"))
        )
    )
    assessments_completed = count(
        assessment_query.where(Assessment.status == "completed")
    )
    assessments_passed = count(
        assessment_query.where(Assessment.passed.is_(True))
    )
    assessments_failed = count(
        assessment_query.where(Assessment.passed.is_(False))
    )
    gmail_messages = count(
        select(func.count()).select_from(GmailMessage).where(
            GmailMessage.user_id == current_user.id
        )
    )
    gmail_attachments = count(
        select(func.count()).select_from(GmailAttachment).join(
            GmailMessage, GmailMessage.id == GmailAttachment.gmail_message_id
        ).where(GmailMessage.user_id == current_user.id)
    )
    assessments_sent = count(assessment_query.where(Assessment.status == "sent"))
    gmail_notifications = count(
        select(func.count()).select_from(HRNotification).where(
            HRNotification.user_id == current_user.id
        )
    )
    gmail_unread_notifications = count(
        select(func.count()).select_from(HRNotification).where(
            HRNotification.user_id == current_user.id,
            HRNotification.is_read.is_(False),
        )
    )
    candidates_hired = count(
        select(func.count()).select_from(Candidate).join(
            Job, Job.id == Candidate.job_id
        ).where(
            Job.created_by_user_id == current_user.id,
            Candidate.status == "hired",
        )
    )

    return {
        "jobs": {
            "total": jobs_total,
            "active": jobs_active,
            "closed": jobs_total - jobs_active,
        },
        "applicants": {
            "unique": unique_applicants,
            "resume_versions": resume_versions,
        },
        "matching": {
            "completed": matching_completed,
            "failed": matching_failed,
        },
        "candidates": {
            "total": candidates_total,
            "assessment_pending": assessment_pending,
            "hired": candidates_hired,
        },
        "assessments": {
            "sent": assessments_sent,
            "completed": assessments_completed,
            "passed": assessments_passed,
            "failed": assessments_failed,
        },
        "gmail": {
            "connected": gmail_connection is not None,
            "gmail_address": (
                gmail_connection.gmail_address
                if gmail_connection is not None else None
            ),
            "connected_at": (
                gmail_connection.connected_at
                if gmail_connection is not None else None
            ),
            "messages": gmail_messages,
            "attachments": gmail_attachments,
            "notifications": gmail_notifications,
            "unread_notifications": gmail_unread_notifications,
        },
    }
