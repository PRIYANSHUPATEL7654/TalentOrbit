
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_evaluation_service import evaluate_resume_for_job
from app.assessment_service import create_assessment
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


def _sync_candidate_from_match(
    db: Session,
    resume_intake: ResumeIntake,
    attachment: GmailAttachment,
    job: Job,
    match: JobMatch,
) -> None:
    """
    Synchronize a completed Gmail resume evaluation with the
    candidate record and send an assessment invitation when ATS-qualified.
    """

    applicant_id = resume_intake.applicant_id

    candidate = None

    # Primary identity: the Gmail sender's recruitment applicant ID.
    if applicant_id is not None:
        candidate = db.scalar(
            select(Candidate).where(
                Candidate.job_id == job.id,
                Candidate.applicant_id == applicant_id,
            )
        )

    # Adopt an existing manually uploaded candidate where possible.
    if candidate is None:
        candidate = db.scalar(
            select(Candidate).where(
                Candidate.job_id == job.id,
                Candidate.email == resume_intake.email,
                Candidate.applicant_id.is_(None),
            )
        )

    ats_score = float(match.ats_score or 0)
    minimum_score = float(
        job.ats_min_score
        if job.ats_min_score is not None
        else 70
    )

    # Do not create a new candidate when the ATS threshold is not met.
    if candidate is None and ats_score < minimum_score:
        return

    evaluation_data = match.evaluation_data or {}

    candidate_values = {
        "applicant_id": applicant_id,
        "resume_intake_id": resume_intake.id,
        "full_name": resume_intake.full_name,
        "email": resume_intake.email,
        "phone": resume_intake.phone,
        "skills": resume_intake.skills or [],
        "experience_years": resume_intake.experience_years,
        "education": resume_intake.education,
        "resume_filename": (
            attachment.original_filename
            or f"resume-{resume_intake.id}"
        ),
        "ats_score": ats_score,
        "matched_skills": evaluation_data.get("matched_skills", []),
        "missing_skills": evaluation_data.get("missing_skills", []),
        "status": (
            "assessment_pending"
            if ats_score >= minimum_score
            else "ats_rejected"
        ),
    }

    if candidate is None:
        candidate = Candidate(
            job_id=job.id,
            **candidate_values,
        )
        db.add(candidate)
    else:
        for field, value in candidate_values.items():
            setattr(candidate, field, value)

    # Save the candidate before attempting assessment generation.
    db.commit()
    db.refresh(candidate)

    # Only ATS-qualified candidates proceed to assessment generation.
    if ats_score < minimum_score:
        return

    # Historical Gmail classification tests must never contact candidates.
    # Candidate and match records are retained for inspection, but no
    # assessment is generated and no candidate-facing email is sent.
    if (
        os.getenv("TALENTORBIT_GMAIL_FULL_HISTORY_TEST", "")
        .strip()
        .lower()
        in {"1", "true", "yes"}
    ):
        logger.info(
            "Skipping assessment creation and invitation in Gmail "
            "full-history test mode for candidate_id=%s, job_id=%s",
            candidate.id,
            job.id,
        )
        return

    # Avoid creating a second assessment for the same resume version.
    existing_assessment = db.scalar(
        select(Assessment).where(
            Assessment.candidate_id == candidate.id,
            Assessment.resume_intake_id == resume_intake.id,
        )
    )

    # Already sent or started assessments must not be replaced.
    # A created assessment can be retried if invitation delivery failed.
    if (
        existing_assessment is not None
        and existing_assessment.status != "created"
    ):
        return

    # Retrieve the Gmail account belonging to this HR user.
    gmail_connection = db.scalar(
        select(GmailConnection).where(
            GmailConnection.user_id == resume_intake.user_id
        )
    )

    if (
        gmail_connection is None
        or not gmail_connection.encrypted_refresh_token
        or "https://www.googleapis.com/auth/gmail.send"
        not in (gmail_connection.scopes or [])
    ):
        logger.warning(
            "Assessment invitation skipped: Gmail send permission missing "
            "for HR user_id=%s",
            resume_intake.user_id,
        )
        return

    if not candidate.email:
        logger.warning(
            "Assessment invitation skipped: candidate email missing "
            "for candidate_id=%s",
            candidate.id,
        )
        return

    try:
        # Generate the assessment and obtain its secure invitation URL.
        assessment_data = create_assessment(
            db=db,
            candidate=candidate,
            job=job,
            resume_intake_id=resume_intake.id,
        )

        # Authenticate using the HR user's connected recruitment Gmail.
        gmail_service = build_authenticated_gmail_service(
            gmail_connection.encrypted_refresh_token
        )

        email_body = (
            f"Hello {candidate.full_name or 'Candidate'},\n\n"
            f"Your application for {job.title} has passed the initial "
            "resume screening.\n\n"
            "You are invited to complete the online assessment.\n\n"
            f"Assessment: {assessment_data['assessment_url']}\n"
            f"Questions: {assessment_data['question_count']}\n"
            f"Duration: {assessment_data['duration_minutes']} minutes\n\n"
            "The assessment timer will begin when you start the assessment.\n\n"
            "Best regards,\n"
            "Recruitment Team"
        )

        # Send the invitation.
        send_email(
            gmail_service=gmail_service,
            recipient=candidate.email,
            subject=f"Assessment Invitation - {job.title}",
            body=email_body,
        )

        # Mark as sent only after Gmail successfully accepts the message.
        assessment = db.get(
            Assessment,
            assessment_data["assessment_id"],
        )

        if assessment is None:
            raise RuntimeError(
                "Assessment disappeared after invitation was sent."
            )

        assessment.status = "sent"
        assessment.sent_at = datetime.now(timezone.utc)

        db.commit()

        logger.info(
            "Assessment invitation sent for candidate_id=%s, job_id=%s",
            candidate.id,
            job.id,
        )

    except Exception:
        db.rollback()
        logger.exception(
            "Assessment invitation failed for candidate_id=%s, job_id=%s",
            candidate.id,
            job.id,
        )


def evaluate_resume_intake_for_active_jobs(
    db: Session,
    resume_intake_id: int,
    user_id: int,
    job_id: int | None = None,
) -> dict:
    """
    Evaluate one successfully extracted resume against all active
    jobs belonging to its HR account.

    Completed evaluations are never repeated.
    Failed evaluations can be retried.
    Candidate records are synchronized after successful evaluations.
    Resume extraction status is not modified by AI failures.
    """

    # 1. Retrieve the resume intake belonging to this HR account.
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

    # 2. Retrieve the original Gmail attachment.
    attachment = db.get(
        GmailAttachment,
        resume_intake.gmail_attachment_id,
    )

    if attachment is None or not attachment.stored_filename:
        raise ValueError(
            "Original resume attachment or stored file is unavailable."
        )

    stored_filename = Path(attachment.stored_filename)

    if stored_filename.name != attachment.stored_filename:
        raise ValueError("Invalid stored resume filename.")

    resume_path = Path(RESUME_STORAGE_DIR) / stored_filename

    if not resume_path.is_file():
        raise FileNotFoundError(
            "Original resume file was not found in storage."
        )

    # 3. Extract complete text from the original resume.
    resume_content = resume_path.read_bytes()

    resume_text = extract_text(
        attachment.original_filename,
        resume_content,
    )

    if not resume_text.strip():
        raise ValueError("No readable text was found in the resume.")

    # 4. Retrieve only this HR account's active jobs.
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

    # 5. Evaluate the resume against each active job.
    for job in jobs:

        existing_match = db.scalar(
            select(JobMatch).where(
                JobMatch.resume_intake_id == resume_intake.id,
                JobMatch.job_id == job.id,
                JobMatch.user_id == user_id,
            )
        )

        # Completed evaluations are not repeated, but candidate
        # synchronization is retried in case it previously failed.
        if existing_match and existing_match.status == "completed":
            try:
                _sync_candidate_from_match(
                    db,
                    resume_intake,
                    attachment,
                    job,
                    existing_match,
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

        # Avoid starting another evaluation for a pending match.
        if existing_match and existing_match.status == "pending":
            result["skipped"] += 1
            continue

        # Create a new match or retry an earlier failed match.
        if existing_match is None:
            match = JobMatch(
                resume_intake_id=resume_intake.id,
                job_id=job.id,
                user_id=user_id,
                status="pending",
            )
            db.add(match)
        else:
            match = existing_match
            match.status = "pending"
            match.error_message = None

        # Persist pending status before the external API call.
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

        # 6. Call the existing Gemini evaluation service.
        try:
            evaluation = evaluate_resume_for_job(
                resume_text=resume_text,
                job_title=job.title,
                job_description=job.description,
                required_skills=job.required_skills or [],
                minimum_experience=job.minimum_experience,
            )

            # 7. Store validated evaluation results.
            match.ats_score = evaluation.ats_score
            match.role_suitability_score = (
                evaluation.role_suitability_score
            )
            match.evaluation_data = evaluation.model_dump(mode="json")
            match.status = "completed"
            match.error_message = None

            db.commit()
            db.refresh(match)

            result["evaluated"] += 1

            result["matches"].append({
                "job_id": job.id,
                "job_title": job.title,
                "ats_score": evaluation.ats_score,
                "role_suitability_score": (
                    evaluation.role_suitability_score
                ),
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
                    "AI evaluation failed. This match can be retried."
                )
                db.commit()

            result["failed"] += 1
            continue

        # 8. Synchronize the candidate and send the assessment invitation.
        try:
            _sync_candidate_from_match(
                db,
                resume_intake,
                attachment,
                job,
                match,
            )
        except Exception:
            db.rollback()
            logger.exception(
                "Candidate synchronization failed for resume %s and job %s",
                resume_intake.id,
                job.id,
            )

    return result
