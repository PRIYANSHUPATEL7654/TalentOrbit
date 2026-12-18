"""
Backend for browser end-to-end tests (Playwright).

Runs the real FastAPI application against a real PostgreSQL database and the
Firebase Auth emulator. Only the external paid/side-effecting services are
replaced: Gmail (FakeGmail: inbox + outbox in memory) and Gemini (FakeGemini).

A small /__e2e control API lets tests seed an application email, read the
emails the system "sent", look up correct answers and reset state.

Safety: refuses to start unless the database name ends with "_e2e" and the
Firebase Auth emulator is configured, so it can never touch real data or
real Firebase users.

Usage (from backend/):
    python -m tests.e2e_server --port 8001
"""

import argparse
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent


class Promote(BaseModel):
    email: str
    role: str = "hr"


class Application(BaseModel):
    name: str
    email: str


def _check_safety() -> None:
    from app.config import settings

    database = make_url(settings.database_url).database or ""
    if not database.endswith("_e2e"):
        sys.exit(f"Refusing to run: database '{database}' does not end with '_e2e'.")
    if not os.getenv("FIREBASE_AUTH_EMULATOR_HOST"):
        sys.exit("Refusing to run: FIREBASE_AUTH_EMULATOR_HOST is not set.")


def _migrate_fresh() -> None:
    """Drop everything and apply all Alembic migrations (tests the chain too)."""
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    from app.config import settings

    engine = create_engine(settings.database_url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()

    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    command.upgrade(config, "head")


def build_app():
    from fastapi import APIRouter, HTTPException
    from sqlalchemy import select, text

    import app.assessment_service as assessment_service
    import app.gmail_inbox_processing_service as inbox_service
    import app.job_matching_service as matching_service
    import app.main as main_module
    import app.resume_processing_service as resume_service
    import app.resume_storage as resume_storage
    from app.config import settings
    from app.database import SessionLocal
    from app.main import app
    from app.models import Assessment, Candidate, GmailConnection, User
    from tests.lifecycle_support import FakeGemini, FakeGmail, apply

    gmail = FakeGmail()
    gemini = FakeGemini()

    storage = Path(tempfile.mkdtemp(prefix="talentorbit-e2e-"))
    for module in (resume_storage, resume_service, inbox_service, matching_service):
        module.RESUME_STORAGE_DIR = storage
    main_module.build_authenticated_gmail_service = lambda token: gmail
    matching_service.build_authenticated_gmail_service = lambda token: gmail
    inbox_service.classify_gmail_email = gemini.classify
    matching_service.evaluate_resume_for_job = gemini.evaluate
    assessment_service.generate_structured = gemini.generate
    settings.gemini_api_key = "e2e-fake-key"

    router = APIRouter(prefix="/__e2e", tags=["e2e"])

    @router.post("/reset")
    def reset():
        with SessionLocal() as db:
            tables = [
                row[0] for row in db.execute(text(
                    "SELECT tablename FROM pg_tables WHERE schemaname='public' "
                    "AND tablename <> 'alembic_version'"
                ))
            ]
            db.execute(text(
                "TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " RESTART IDENTITY CASCADE"
            ))
            db.commit()
        gmail.inbox.clear()
        gmail.attachments.clear()
        gmail.sent.clear()
        gmail.fail_send = False
        return {"ok": True}

    @router.post("/users/activate")
    def activate(body: Promote):
        """Activate a signed-up user with a role (used to bootstrap the first admin)."""
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.email == body.email.lower()))
            if user is None:
                raise HTTPException(404, "User has not signed in yet.")
            user.role = body.role
            user.is_active = True
            db.commit()
            return {"id": user.id}

    @router.post("/gmail/connect")
    def connect_gmail(body: Promote):
        """Simulate a completed Gmail OAuth consent for an HR user."""
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.email == body.email.lower()))
            if user is None:
                raise HTTPException(404, "Unknown user.")
            db.add(GmailConnection(
                user_id=user.id,
                gmail_address="careers@talentorbit.test",
                encrypted_refresh_token="e2e-fake",
                scopes=[
                    "https://www.googleapis.com/auth/gmail.readonly",
                    "https://www.googleapis.com/auth/gmail.send",
                ],
                recruitment_sync_started_at=datetime.now(timezone.utc) - timedelta(minutes=5),
            ))
            db.commit()
            return {"ok": True}

    @router.post("/inbox/applications")
    def add_application(body: Application):
        return {"message_id": apply(gmail, body.name, body.email)}

    @router.post("/gmail/fail-send/{flag}")
    def fail_send(flag: bool):
        gmail.fail_send = flag
        return {"fail_send": flag}

    @router.get("/sent")
    def sent():
        return gmail.sent

    @router.get("/answers/{email}")
    def answers(email: str):
        with SessionLocal() as db:
            assessment = db.scalar(
                select(Assessment).join(Candidate, Assessment.candidate_id == Candidate.id)
                .where(Candidate.email == email.lower())
                .order_by(Assessment.id.desc())
            )
            if assessment is None:
                raise HTTPException(404, "No assessment.")
            return [q["correct_option"] for q in assessment.questions]

    app.include_router(router)
    return app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()

    sys.path.insert(0, str(BACKEND_DIR))
    _check_safety()
    _migrate_fresh()

    import uvicorn

    uvicorn.run(build_app(), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
