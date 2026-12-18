"""
Shared fixtures for end-to-end recruitment lifecycle tests.

Nothing here contacts Google or Gemini:
- FakeGmail implements the subset of the Gmail API used by TalentOrbit
  (list, get metadata/full, attachments.get, send) so the real sync, download,
  parsing and email-sending code paths run.
- Gemini calls are replaced with deterministic stubs.
"""

from __future__ import annotations

import base64
import email
import io
import re
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.assessment_service as assessment_service
import app.gmail_inbox_processing_service as inbox_service
import app.job_matching_service as matching_service
import app.main as main_module
import app.resume_processing_service as resume_service
import app.gmail_attachment_service as attachment_service
import app.resume_storage as resume_storage
from app import dependencies
from app.ai_schemas import EmailAttachmentClassification, EmailClassification, ResumeEvaluation
from app.assessment_service import AssessmentQuestion, AssessmentQuestionSet
from app.config import settings
from app.database import Base, get_db
from app.email_models import GmailEmailClassification, HRNotification  # noqa: F401
from app.main import app
from app.models import GmailConnection, User

HR_USER_ID = 10
OTHER_HR_USER_ID = 20
CORRECT_OPTION = 1


def make_docx(text: str) -> bytes:
    document = Document()
    for line in text.splitlines():
        document.add_paragraph(line)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def resume_text(name: str, email_address: str, extra: str = "") -> str:
    return (
        f"{name}\n{email_address}\n+91 9876543210\n"
        "Skills\nPython, FastAPI, SQL, Docker\n"
        "Projects\nBuilt a recruitment automation platform with FastAPI\n"
        "Experience\n3 years of experience as a backend developer\n"
        "Education\nB.Tech Computer Science\n"
        "Achievements\nWon a national hackathon\n"
        f"{extra}\n"
    )


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii")


class FakeGmail:
    """In-memory stand-in for googleapiclient's Gmail resource."""

    def __init__(self):
        self.inbox: dict[str, dict] = {}
        self.attachments: dict[tuple[str, str], bytes] = {}
        self.sent: list[dict] = []
        self.fail_send = False
        self.fail_list = False
        self._counter = 0

    # -- test helpers -----------------------------------------------------
    def add_message(
        self,
        sender: str,
        subject: str = "Application",
        body: str = "Please find my resume attached.",
        attachments: list[tuple[str, bytes]] | None = None,
        received_at: datetime | None = None,
    ) -> str:
        self._counter += 1
        message_id = f"msg-{self._counter}"
        received = received_at or datetime.now(timezone.utc)
        parts = [{
            "mimeType": "text/plain",
            "filename": "",
            "body": {"data": _b64(body.encode())},
        }]
        for index, (filename, content) in enumerate(attachments or []):
            attachment_id = f"att-{self._counter}-{index}"
            self.attachments[(message_id, attachment_id)] = content
            parts.append({
                "mimeType": (
                    "application/pdf" if filename.endswith(".pdf")
                    else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                ),
                "filename": filename,
                "body": {"attachmentId": attachment_id, "size": len(content)},
            })
        self.inbox[message_id] = {
            "id": message_id,
            "threadId": f"thread-{self._counter}",
            "internalDate": str(int(received.timestamp() * 1000)),
            "payload": {
                "mimeType": "multipart/mixed",
                "headers": [
                    {"name": "From", "value": sender},
                    {"name": "Subject", "value": subject},
                ],
                "parts": parts,
            },
        }
        return message_id

    def sent_links(self, kind: str) -> list[str]:
        links = []
        for item in self.sent:
            links.extend(re.findall(rf"/{kind}/([A-Za-z0-9_\-]+)", item["body"]))
        return links

    # -- Gmail API surface ---------------------------------------------------
    def users(self):
        return self

    def execute(self):  # pragma: no cover - replaced per call
        raise NotImplementedError

    def messages_api(self):
        return self

    def messages(self):  # noqa: D401 - Gmail API naming
        gmail = self

        class _Request:
            def __init__(self, fn):
                self._fn = fn

            def execute(self):
                return self._fn()

        class _Attachments:
            def get(self, userId, messageId, id):
                return _Request(lambda: {"data": _b64(gmail.attachments[(messageId, id)])})

        class _Messages:
            def list(self, userId, q, maxResults, pageToken=None):
                def run():
                    if gmail.fail_list:
                        raise ConnectionError("Gmail unavailable")
                    return {"messages": [{"id": key} for key in gmail.inbox]}
                return _Request(run)

            def get(self, userId, id, format, metadataHeaders=None):
                return _Request(lambda: gmail.inbox[id])

            def attachments(self):
                return _Attachments()

            def send(self, userId, body):
                def run():
                    if gmail.fail_send:
                        raise ConnectionError("Gmail send unavailable")
                    raw = base64.urlsafe_b64decode(body["raw"] + "=" * (-len(body["raw"]) % 4))
                    parsed = email.message_from_bytes(raw)
                    gmail.sent.append({
                        "to": parsed["To"],
                        "subject": parsed["Subject"],
                        "body": parsed.get_payload(decode=True).decode(),
                    })
                    return {"id": f"sent-{len(gmail.sent)}"}
                return _Request(run)

        return _Messages()


class FakeGemini:
    """Deterministic replacements for every Gemini-backed function."""

    def __init__(self):
        self.evaluation_calls = 0
        self.generation_calls = 0
        self.classification_calls = 0
        self.evaluation_available = True
        self.category_scores = {
            "technical_skills_score": 26,
            "project_experience_score": 20,
            "professional_experience_score": 12,
            "job_description_alignment_score": 13,
            "education_certifications_score": 4,
            "achievements_score": 8,
        }

    def classify(self, sender, subject, email_body, attachments=None):
        self.classification_calls += 1
        return EmailClassification(
            email_category="candidate_application",
            confidence=0.97,
            attachments=[
                EmailAttachmentClassification(
                    attachment_index=index,
                    document_type="resume",
                    confidence=0.96,
                    reason="Contains education, skills and experience.",
                )
                for index, _ in enumerate(attachments or [])
            ],
            requested_role_hint=None,
            classification_summary="Candidate application with resume.",
        )

    def evaluate(self, **kwargs):
        self.evaluation_calls += 1
        if not self.evaluation_available:
            raise RuntimeError("AI resume evaluation failed. The evaluation can be retried.")
        return ResumeEvaluation(
            **self.category_scores,
            role_suitability_score=82,
            matched_skills=["python", "fastapi"],
            missing_skills=[],
            strengths=["Relevant backend projects"],
            gaps=[],
            evidence=["Built a recruitment automation platform with FastAPI"],
            evaluation_summary="Strong backend candidate.",
        )

    def generate(self, prompt, schema, **kwargs):
        self.generation_calls += 1
        count = int(re.search(r"Create exactly (\d+)", prompt).group(1))
        return AssessmentQuestionSet(
            questions=[
                AssessmentQuestion(
                    question=f"Which statement about topic number {self.generation_calls}-{i} is correct?",
                    options=[f"Option A{i}", f"Option B{i}", f"Option C{i}", f"Option D{i}"],
                    correct_option=CORRECT_OPTION,
                    explanation="Option B is the correct statement.",
                    topic="Python",
                    difficulty="medium",
                )
                for i in range(count)
            ]
        )


@pytest.fixture
def lifecycle(monkeypatch, tmp_path):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with TestSession() as session:
        session.add_all([
            User(id=HR_USER_ID, firebase_uid="hr-1", email="hr@example.com",
                 full_name="HR One", role="hr", is_active=True),
            User(id=OTHER_HR_USER_ID, firebase_uid="hr-2", email="hr2@example.com",
                 full_name="HR Two", role="hr", is_active=True),
        ])
        session.add(GmailConnection(
            user_id=HR_USER_ID,
            gmail_address="careers@example.com",
            encrypted_refresh_token="encrypted",
            scopes=[
                "https://www.googleapis.com/auth/gmail.readonly",
                "https://www.googleapis.com/auth/gmail.send",
            ],
            recruitment_sync_started_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
        ))
        session.commit()

    gmail = FakeGmail()
    gemini = FakeGemini()
    current_user = {"id": HR_USER_ID}

    def override_db():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    def override_user():
        return SimpleNamespace(id=current_user["id"], role="hr", is_active=True,
                               email="hr@example.com")

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[dependencies.get_current_user] = override_user

    storage = tmp_path / "resumes"
    for module in (resume_storage, resume_service, inbox_service, matching_service):
        monkeypatch.setattr(module, "RESUME_STORAGE_DIR", storage)
    monkeypatch.setattr(main_module, "pg_insert", sqlite_insert)
    monkeypatch.setattr(main_module, "build_authenticated_gmail_service", lambda token: gmail)
    monkeypatch.setattr(matching_service, "build_authenticated_gmail_service", lambda token: gmail)
    monkeypatch.setattr(inbox_service, "classify_gmail_email", gemini.classify)
    monkeypatch.setattr(matching_service, "evaluate_resume_for_job", gemini.evaluate)
    monkeypatch.setattr(assessment_service, "generate_structured", gemini.generate)
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(settings, "frontend_url", "http://localhost:5173")
    assert attachment_service  # imported for storage side effects

    client = TestClient(app)

    yield SimpleNamespace(
        client=client,
        gmail=gmail,
        gemini=gemini,
        Session=TestSession,
        current_user=current_user,
    )

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def create_job(client, **overrides) -> dict:
    payload = {
        "title": "Backend Engineer",
        "description": "Build and maintain FastAPI services for recruitment automation.",
        "required_skills": ["Python", "FastAPI"],
        "required_qualifications": ["B.Tech or equivalent"],
        "minimum_experience": 1,
        "total_positions": 1,
        "assessment_question_count": 5,
        "assessment_duration_minutes": 30,
        "salary_min": 600000,
        "salary_max": 900000,
        "location": "Remote",
    }
    payload.update(overrides)
    response = client.post("/api/v1/jobs", json=payload)
    assert response.status_code == 201, response.text
    return response.json()["job"]


def apply(gmail: FakeGmail, name: str, address: str, extra: str = "",
          filename: str = "resume.docx", content: bytes | None = None) -> str:
    return gmail.add_message(
        sender=f"{name} <{address}>",
        attachments=[(filename, content or make_docx(resume_text(name, address, extra)))],
    )
