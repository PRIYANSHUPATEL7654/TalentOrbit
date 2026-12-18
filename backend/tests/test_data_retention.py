"""Resumes and irrelevant email data are not kept after processing."""

from sqlalchemy import func, select

from app.email_models import GmailEmailClassification
from app.models import Candidate, GmailAttachment, GmailMessage, JobMatch, ResumeFile, ResumeIntake
from tests.lifecycle_support import apply, create_job, lifecycle  # noqa: F401 - fixture


def sync(env):
    response = env.client.post("/api/v1/gmail/sync")
    assert response.status_code == 200, response.text
    return response.json()


def test_resume_file_is_deleted_once_processing_completes(lifecycle):
    env = lifecycle
    create_job(env.client)
    apply(env.gmail, "Alice Sharma", "alice@example.com")

    result = sync(env)

    assert result["retention"]["resume_files_deleted"] == 1
    with env.Session() as db:
        assert db.scalar(select(func.count()).select_from(ResumeFile)) == 0
        assert db.scalar(select(GmailAttachment)).stored_filename is None
        intake = db.scalar(select(ResumeIntake))
        assert intake.structured_data is None
        # Stored as SQL NULL, not as a JSON "null" value.
        assert db.scalar(
            select(func.count()).select_from(ResumeIntake).where(ResumeIntake.structured_data.is_(None))
        ) == 1
        # The summary the workflow needs is kept.
        candidate = db.scalar(select(Candidate))
        assert candidate.full_name == "Alice Sharma"
        assert candidate.skills
        assert db.scalar(select(JobMatch)).ats_score is not None


def test_resume_is_kept_until_a_failed_evaluation_is_retried(lifecycle):
    env = lifecycle
    create_job(env.client)
    env.gemini.evaluation_available = False
    apply(env.gmail, "Alice Sharma", "alice@example.com")

    sync(env)
    with env.Session() as db:
        assert db.scalar(select(JobMatch)).status == "failed"
        assert db.scalar(select(func.count()).select_from(ResumeFile)) == 1

    env.gemini.evaluation_available = True
    sync(env)
    with env.Session() as db:
        assert db.scalar(select(JobMatch)).status == "completed"
        assert db.scalar(select(func.count()).select_from(ResumeFile)) == 0


def test_identical_resume_sent_again_is_not_stored(lifecycle):
    env = lifecycle
    create_job(env.client)
    apply(env.gmail, "Alice Sharma", "alice@example.com")
    sync(env)
    apply(env.gmail, "Alice Sharma", "alice@example.com")
    sync(env)

    with env.Session() as db:
        assert db.scalar(select(func.count()).select_from(ResumeFile)) == 0
        assert db.scalar(select(func.count()).select_from(GmailAttachment)) == 2


def test_emails_that_are_not_applications_keep_no_details(lifecycle):
    env = lifecycle
    create_job(env.client)
    env.gmail.add_message(
        sender="Newsletter <news@example.com>", subject="Weekly offers", body="Sale!"
    )

    sync(env)

    with env.Session() as db:
        message = db.scalar(select(GmailMessage))
        assert message.status == "processed"
        assert message.gmail_message_id  # kept so it is never processed twice
        assert message.sender is None and message.subject is None
        classification = db.scalar(select(GmailEmailClassification))
        assert classification.classification_summary is None
        assert classification.email_body is None

    # A later sync does not pick it up again.
    assert sync(env)["new_messages_registered"] == 0
