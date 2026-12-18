
import contextvars
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_evaluation_service import (
    ATS_EVALUATION_VERSION,
    ATS_RUBRIC,
    evaluate_resume_for_job,
)
from app.assessment_service import create_assessment
from app.config import settings
from app.gmail_service import (
    build_authenticated_gmail_service,
    send_email,
)
from app.models import (
    Assessment,
    Candidate,
    GmailAttachment,
    GmailConnection,
    Job,
    JobMatch,
    ResumeIntake,
)
from app.resume_parser import extract_text
from app.resume_storage import RESUME_STORAGE_DIR


logger = logging.getLogger(__name__)

GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"

# Candidate statuses whose stage may still be changed by a resume evaluation.
# Once a candidate has received an assessment, later resume versions update
# the profile but never move the candidate backwards or re-invite them.
EARLY_CANDIDATE_STATUSES = {
    "review",
    "shortlisted",
    "ats_rejected",
    "no_vacancy",
    "assessment_pending",
}


# Candidates whose invitation was already attempted in the current sync run,
# so the recovery sweep does not immediately retry the same delivery.
_invitation_attempts: contextvars.ContextVar[set | None] = contextvars.ContextVar(
    "invitation_attempts", default=None
)


def begin_sync_run() -> None:
    _invitation_attempts.set(set())


def attempted_this_run(candidate_id: int) -> bool:
    attempted = _invitation_attempts.get()
    return attempted is not None and candidate_id in attempted


def _mark_attempted(candidate_id: int) -> None:
    attempted = _invitation_attempts.get()
    if attempted is not None:
        attempted.add(candidate_id)


def job_has_vacancy(job: Job) -> bool:
    return bool(job.is_active) and (
        (job.allocated_positions or 0) < (job.total_positions or 0)
    )


def get_gmail_sender_service(db: Session, user_id: int):
    """Return an authenticated Gmail service able to send, or None."""

    connection = db.scalar(
        select(GmailConnection).where(GmailConnection.user_id == user_id)
    )

    if (
        connection is None
        or not connection.encrypted_refresh_token
        or GMAIL_SEND_SCOPE not in (connection.scopes or [])
    ):
        return None

    return build_authenticated_gmail_service(
        connection.encrypted_refresh_token
    )


def _candidate_has_active_assessment(db: Session, candidate_id: int) -> bool:
    """True when an assessment beyond the unsent 'created' state exists."""

    return (
        db.scalar(
            select(Assessment.id).where(
                Assessment.candidate_id == candidate_id,
                Assessment.status != "created",
            ).limit(1)
        )
        is not None
    )


def _full_history_test_mode() -> bool:
    return (
        os.getenv("TALENTORBIT_GMAIL_FULL_HISTORY_TEST", "").strip().lower()
        in {"1", "true", "yes"}
    )


def ensure_assessment_invitation(
    db: Session,
    candidate: Candidate,
    job: Job,
    gmail_service=None,
) -> str:
    """
    Make sure an ATS-qualified candidate has exactly one delivered invitation.

    Returns a short outcome label. Safe to call repeatedly: an invitation is
    never duplicated, and an undelivered one is retried.
    """

    if candidate.status not in EARLY_CANDIDATE_STATUSES:
        return "not_eligible"

    if _candidate_has_active_assessment(db, candidate.id):
        return "already_invited"

    if not job_has_vacancy(job):
        candidate.status = "no_vacancy"
        db.commit()
        return "no_vacancy"

    if _full_history_test_mode():
        logger.info(
            "Skipping assessment invitation in Gmail full-history test mode "
            "for candidate_id=%s",
            candidate.id,
        )
        return "test_mode"

    if not candidate.email:
        logger.warning(
            "Assessment invitation skipped: candidate email missing "
            "for candidate_id=%s",
            candidate.id,
        )
        return "missing_email"

    candidate.status = "assessment_pending"
    db.commit()
    _mark_attempted(candidate.id)

    if gmail_service is None:
        try:
            gmail_service = get_gmail_sender_service(db, job.created_by_user_id)
        except Exception:
            logger.exception("Could not authenticate Gmail for invitations")
            gmail_service = None

    if gmail_service is None:
        logger.warning(
            "Assessment invitation deferred: Gmail send permission missing "
            "for HR user_id=%s",
            job.created_by_user_id,
        )
        return "gmail_unavailable"

    try:
        assessment_data = create_assessment(
            db=db,
            candidate=candidate,
            job=job,
            resume_intake_id=candidate.resume_intake_id,
        )
    except Exception:
        db.rollback()
        logger.exception(
            "Assessment generation failed for candidate_id=%s", candidate.id
        )
        return "generation_failed"

    assessment = db.get(Assessment, assessment_data["assessment_id"])

    email_body = (
        f"Hello {candidate.full_name or 'Candidate'},\n\n"
        f"Your application for {job.title} has passed the initial "
        "resume screening.\n\n"
        "You are invited to complete the online assessment.\n\n"
        f"Assessment link: {assessment_data['assessment_url']}\n"
        f"Questions: {assessment_data['question_count']}\n"
        f"Duration: {assessment_data['duration_minutes']} minutes\n"
        f"Passing score: {job.assessment_pass_score:g}%\n\n"
        "The timer starts only when you begin the assessment. "
        "Leaving the assessment tab or window is recorded; after "
        f"{assessment.max_violations if assessment else 3} recorded violations "
        "the assessment is submitted automatically.\n\n"
        "This link is personal. Please do not share it.\n\n"
        "Best regards,\n"
        "Recruitment Team"
    )

    try:
        send_email(
            gmail_service=gmail_service,
            recipient=candidate.email,
            subject=f"Assessment Invitation - {job.title}",
            body=email_body,
        )
    except Exception as exc:
        db.rollback()
        logger.exception(
            "Assessment invitation delivery failed for candidate_id=%s",
            candidate.id,
        )
        assessment = db.get(Assessment, assessment_data["assessment_id"])
        if assessment is not None:
            assessment.delivery_attempts = (assessment.delivery_attempts or 0) + 1
            assessment.last_delivery_error = type(exc).__name__
            db.commit()
        return "delivery_failed"

    assessment = db.get(Assessment, assessment_data["assessment_id"])
    if assessment is None:
        raise RuntimeError("Assessment disappeared after invitation was sent.")

    assessment.status = "sent"
    assessment.sent_at = datetime.now(timezone.utc)
    assessment.delivery_attempts = (assessment.delivery_attempts or 0) + 1
    assessment.last_delivery_error = None
    candidate.status = "assessment_invited"
    db.commit()

    logger.info(
        "Assessment invitation sent for candidate_id=%s, job_id=%s",
        candidate.id,
        job.id,
    )
    return "sent"


def _sync_candidate_from_match(
    db: Session,
    resume_intake: ResumeIntake,
    attachment: GmailAttachment,
    job: Job,
    match: JobMatch,
    gmail_service=None,
) -> None:
    """
    Synchronize a completed resume evaluation with the candidate record and
    invite ATS-qualified candidates to the assessment.

    One candidate per (job, applicant). A newer resume version updates the
    same candidate; an older version never overwrites a newer one.
    """

    applicant_id = resume_intake.applicant_id
    candidate = None

    if applicant_id is not None:
        candidate = db.scalar(
            select(Candidate).where(
                Candidate.job_id == job.id,
                Candidate.applicant_id == applicant_id,
            )
        )

    if candidate is None and resume_intake.email:
        candidate = db.scalar(
            select(Candidate).where(
                Candidate.job_id == job.id,
                Candidate.email == resume_intake.email,
            )
        )

    ats_score = float(match.ats_score or 0)
    minimum_score = float(
        job.ats_min_score if job.ats_min_score is not None else 70
    )
    qualified = ats_score >= minimum_score

    if candidate is None and not qualified:
        return

    # Never let an older resume version overwrite a newer one.
    if (
        candidate is not None
        and candidate.resume_intake_id is not None
        and candidate.resume_intake_id > resume_intake.id
    ):
        return

    evaluation_data = match.evaluation_data or {}

    profile_values = {
        "resume_intake_id": resume_intake.id,
        "full_name": (resume_intake.full_name or "Unknown Candidate")[:150],
        "phone": resume_intake.phone,
        "skills": resume_intake.skills or [],
        "experience_years": resume_intake.experience_years,
        "education": resume_intake.education,
        "resume_filename": (
            attachment.original_filename or f"resume-{resume_intake.id}"
        ),
        "ats_score": ats_score,
        "matched_skills": evaluation_data.get("matched_skills", []),
        "missing_skills": evaluation_data.get("missing_skills", []),
        "ats_evaluation_version": evaluation_data.get("evaluation_version"),
    }

    if candidate is None:
        candidate = Candidate(
            job_id=job.id,
            applicant_id=applicant_id,
            email=resume_intake.email,
            status="assessment_pending",
            **profile_values,
        )
        db.add(candidate)
    else:
        for field, value in profile_values.items():
            setattr(candidate, field, value)
        if candidate.applicant_id is None:
            candidate.applicant_id = applicant_id
        if resume_intake.email and candidate.status in EARLY_CANDIDATE_STATUSES:
            candidate.email = resume_intake.email

        if candidate.status in EARLY_CANDIDATE_STATUSES and not (
            _candidate_has_active_assessment(db, candidate.id)
            if candidate.id
            else False
        ):
            candidate.status = (
                "assessment_pending" if qualified else "ats_rejected"
            )

    db.commit()
    db.refresh(candidate)

    if not qualified:
        return

    ensure_assessment_invitation(db, candidate, job, gmail_service=gmail_service)


def _load_resume_text(attachment: GmailAttachment) -> str:
    stored_filename = Path(attachment.stored_filename)

    if stored_filename.name != attachment.stored_filename:
        raise ValueError("Invalid stored resume filename.")

    resume_path = Path(RESUME_STORAGE_DIR) / stored_filename

    if not resume_path.is_file():
        raise FileNotFoundError(
            "Original resume file was not found in storage."
        )

    resume_text = extract_text(
        attachment.original_filename,
        resume_path.read_bytes(),
    )

    if not resume_text.strip():
        raise ValueError("No readable text was found in the resume.")

    return resume_text


def evaluation_payload(evaluation) -> dict:
    """Serialize a validated evaluation with its server-computed totals."""

    data = evaluation.model_dump(mode="json")
    data["ats_score"] = evaluation.ats_score
    data["evaluation_version"] = ATS_EVALUATION_VERSION
    data["rubric"] = ATS_RUBRIC
    return data


def evaluate_resume_intake_for_active_jobs(
    db: Session,
    resume_intake_id: int,
    user_id: int,
    job_id: int | None = None,
    gmail_service=None,
) -> dict:
    """
    Evaluate one extracted resume against the HR account's active jobs.

    Completed evaluations are never repeated (no duplicate Gemini usage).
    Failed evaluations are retried up to JOB_MATCH_MAX_ATTEMPTS.
    Candidate records are synchronized after successful evaluations.
    """

    resume_intake = db.scalar(
        select(ResumeIntake).where(
            ResumeIntake.id == resume_intake_id,
            ResumeIntake.user_id == user_id,
        )
    )

    if resume_intake is None:
        raise ValueError(
            "Resume intake was not found for this HR account."
        )

    if resume_intake.processing_status != "extracted":
        raise ValueError(
            "Resume must be successfully extracted before AI evaluation."
        )

    attachment = db.get(
        GmailAttachment,
        resume_intake.gmail_attachment_id,
    )

    if attachment is None or not attachment.stored_filename:
        raise ValueError(
            "Original resume attachment or stored file is unavailable."
        )

    jobs_query = select(Job).where(
        Job.created_by_user_id == user_id,
        Job.is_active.is_(True),
    )

    if job_id is not None:
        jobs_query = jobs_query.where(Job.id == job_id)

    jobs = db.scalars(jobs_query).all()

    result = {
        "resume_intake_id": resume_intake.id,
        "jobs_found": len(jobs),
        "evaluated": 0,
        "failed": 0,
        "skipped": 0,
        "matches": [],
    }

    resume_text: str | None = None

    for job in jobs:

        existing_match = db.scalar(
            select(JobMatch).where(
                JobMatch.resume_intake_id == resume_intake.id,
                JobMatch.job_id == job.id,
                JobMatch.user_id == user_id,
            )
        )

        if existing_match and existing_match.status == "completed":
            try:
                _sync_candidate_from_match(
                    db, resume_intake, attachment, job, existing_match,
                    gmail_service=gmail_service,
                )
            except Exception:
                db.rollback()
                logger.exception(
                    "Candidate synchronization failed for resume %s and job %s",
                    resume_intake.id,
                    job.id,
                )

            result["skipped"] += 1
            continue

        # A pending match that is recent is being evaluated elsewhere.
        if existing_match and existing_match.status == "pending":
            updated = existing_match.updated_at
            if updated is not None and updated.tzinfo is None:
                updated = updated.replace(tzinfo=timezone.utc)
            if updated is None or updated > datetime.now(timezone.utc) - timedelta(minutes=30):
                result["skipped"] += 1
                continue

        if (
            existing_match is not None
            and existing_match.status == "failed"
            and (existing_match.attempt_count or 0) >= settings.job_match_max_attempts
        ):
            result["skipped"] += 1
            continue

        if existing_match is None:
            match = JobMatch(
                resume_intake_id=resume_intake.id,
                job_id=job.id,
                user_id=user_id,
                status="pending",
                attempt_count=0,
            )
            db.add(match)
        else:
            match = existing_match
            match.status = "pending"
            match.error_message = None

        match.attempt_count = (match.attempt_count or 0) + 1

        try:
            db.commit()
            db.refresh(match)
        except Exception:
            db.rollback()
            logger.exception(
                "Could not initialize JobMatch for resume %s and job %s",
                resume_intake.id,
                job.id,
            )
            result["failed"] += 1
            continue

        try:
            if resume_text is None:
                resume_text = _load_resume_text(attachment)

            evaluation = evaluate_resume_for_job(
                resume_text=resume_text,
                job_title=job.title,
                job_description=job.description,
                required_skills=job.required_skills or [],
                minimum_experience=job.minimum_experience,
                required_qualifications=job.required_qualifications or [],
            )

            match.ats_score = evaluation.ats_score
            match.role_suitability_score = evaluation.role_suitability_score
            match.evaluation_data = evaluation_payload(evaluation)
            match.status = "completed"
            match.error_message = None

            db.commit()
            db.refresh(match)

            result["evaluated"] += 1
            result["matches"].append({
                "job_id": job.id,
                "job_title": job.title,
                "ats_score": evaluation.ats_score,
                "role_suitability_score": evaluation.role_suitability_score,
                "status": "completed",
            })

        except Exception:
            db.rollback()

            logger.exception(
                "AI evaluation failed for resume %s and job %s",
                resume_intake.id,
                job.id,
            )

            failed_match = db.scalar(
                select(JobMatch).where(
                    JobMatch.resume_intake_id == resume_intake.id,
                    JobMatch.job_id == job.id,
                    JobMatch.user_id == user_id,
                )
            )

            if failed_match is not None:
                failed_match.status = "failed"
                failed_match.error_message = (
                    "AI evaluation failed. This match will be retried "
                    "automatically."
                )
                db.commit()

            result["failed"] += 1
            continue

        try:
            _sync_candidate_from_match(
                db, resume_intake, attachment, job, match,
                gmail_service=gmail_service,
            )
        except Exception:
            db.rollback()
            logger.exception(
                "Candidate synchronization failed for resume %s and job %s",
                resume_intake.id,
                job.id,
            )

    return result
