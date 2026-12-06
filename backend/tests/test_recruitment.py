
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import dependencies
from app.database import get_db
from app.main import app
from fastapi.testclient import TestClient
from app.models import Job, JobMatch, ResumeIntake, GmailConnection, Assessment

class FakeDB:
    def __init__(self, resume_intakes):
        self.resume_intakes = resume_intakes

    def scalars(self, query):
        # Extract the HR user ID from the SQLAlchemy query.
        params = query.whereclause.compile().params
        user_id = next(iter(params.values()))

        results = [
            intake
            for intake in self.resume_intakes
            if intake.user_id == user_id
        ]

        if "candidate_application" in params.values():
            results = [
                intake
                for intake in results
                if intake.email_category == "candidate_application"
            ]

        limit = query._limit_clause
        offset = query._offset_clause

        if offset is not None:
            results = results[offset.value:]

        if limit is not None:
            results = results[:limit.value]

        results.sort(
            key=lambda intake: intake.created_at,
            reverse=True,
        )

        return SimpleNamespace(all=lambda: results)


def make_user(user_id, role="hr"):
    return SimpleNamespace(
        id=user_id,
        role=role,
        is_active=True,
    )


def make_intake(intake_id, user_id, name, email_category="candidate_application"):
    now = datetime.now(timezone.utc)

    return SimpleNamespace(
        id=intake_id,
        user_id=user_id,
        full_name=name,
        email=f"{name.lower().replace(' ', '.')}@example.com",
        phone="1234567890",
        skills=["python", "fastapi"],
        experience_years=2.0,
        education="B.Tech Computer Science",
        requested_role="Python Developer",
        processing_status="extracted",
        processing_error=None,
        email_category=email_category,
        created_at=now,
        updated_at=now,
    )


@pytest.fixture
def setup_api():
    intakes = [
        make_intake(1, 10, "HR One Candidate"),
        make_intake(2, 20, "HR Two Candidate"),
        make_intake(3, 10, "HR One Candidate Two"),
    ]

    db = FakeDB(intakes)
    client = TestClient(app)

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db

    def set_current_user(user):
        def override_current_user():
            if isinstance(user, Exception):
                raise user
            return user

        app.dependency_overrides[
            dependencies.get_current_user
        ] = override_current_user

    yield client, set_current_user

    app.dependency_overrides.clear()


def test_hr_can_list_own_resume_intakes(setup_api):
    client, set_user = setup_api
    set_user(make_user(10))

    response = client.get("/api/v1/resume-intakes")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 2
    assert all(
        item["full_name"].startswith("HR One")
        for item in data
    )


def test_hr_cannot_see_another_hrs_resume_intakes(setup_api):
    client, set_user = setup_api
    set_user(make_user(20))

    response = client.get("/api/v1/resume-intakes")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 1
    assert data[0]["full_name"] == "HR Two Candidate"


def test_resume_intake_pagination(setup_api):
    client, set_user = setup_api
    set_user(make_user(10))

    response = client.get(
        "/api/v1/resume-intakes?limit=1&offset=0"
    )

    assert response.status_code == 200
    assert len(response.json()) == 1


def test_non_hr_cannot_access_resume_intakes(setup_api):
    client, set_user = setup_api
    set_user(make_user(30, role="admin"))

    response = client.get("/api/v1/resume-intakes")

    assert response.status_code == 403


def test_unauthenticated_user_cannot_access_resume_intakes(setup_api):
    client, set_user = setup_api

    set_user(
        HTTPException(
            status_code=401,
            detail="Authentication required",
        )
    )

    response = client.get("/api/v1/resume-intakes")

    assert response.status_code == 401


def test_hr_can_list_matches_for_own_job(setup_api):
    client, set_user = setup_api

    set_user(make_user(10))

    now = datetime.now(timezone.utc)

    job = SimpleNamespace(
        id=101,
        created_by_user_id=10,
        title="AI Engineer",
        is_active=True,
    )

    intake = make_intake(10, 10, "Candidate One")

    match = SimpleNamespace(
        id=501,
        job_id=101,
        user_id=10,
        resume_intake_id=10,
        ats_score=82.0,
        role_suitability_score=90.0,
        status="completed",
        error_message=None,
        created_at=now,
        updated_at=now,
    )

    class MatchDB(FakeDB):
        def scalar(self, query):
            if query.column_descriptions[0]["entity"] is Job:
                return job if job.created_by_user_id == 10 else None
            return None

        def execute(self, query):
            return SimpleNamespace(
                all=lambda: [(match, intake)]
            )

    db = MatchDB([])

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db

    response = client.get("/api/v1/jobs/101/matches")

    assert response.status_code == 200

    data = response.json()

    assert data["job"]["title"] == "AI Engineer"
    assert data["total_matches"] == 1
    assert data["matches"][0]["candidate_name"] == "Candidate One"
    assert data["matches"][0]["ats_score"] == 82.0
    assert data["matches"][0]["role_suitability_score"] == 90.0


def test_hr_cannot_access_another_hrs_job_matches(setup_api):
    client, set_user = setup_api

    set_user(make_user(10))

    class ForeignJobDB(FakeDB):
        def scalar(self, query):
            return None

    db = ForeignJobDB([])

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db

    response = client.get("/api/v1/jobs/202/matches")

    assert response.status_code == 404


def test_admin_cannot_access_hr_job_matches(setup_api):
    client, set_user = setup_api

    set_user(make_user(10, role="admin"))

    response = client.get("/api/v1/jobs/101/matches")

    assert response.status_code == 403


def test_hr_can_view_complete_ai_evaluation(setup_api):
    client, set_user = setup_api
    set_user(make_user(10))

    now = datetime.now(timezone.utc)

    job = SimpleNamespace(
        id=101,
        created_by_user_id=10,
        title="AI Engineer",
        description="Build AI applications using Python.",
        required_skills=["python", "machine learning"],
        minimum_experience=1.0,
        is_active=True,
    )

    intake = make_intake(10, 10, "Candidate One")

    evaluation = {
        "technical_skills_score": 28,
        "project_experience_score": 22,
        "professional_experience_score": 12,
        "job_description_alignment_score": 14,
        "education_certifications_score": 5,
        "achievements_score": 8,
        "role_suitability_score": 90,
        "matched_skills": ["python"],
        "missing_skills": ["machine learning"],
        "strengths": ["Strong Python projects"],
        "gaps": ["Limited professional experience"],
        "evidence": ["Built a Python-based AI application"],
        "evaluation_summary": "Strong candidate for the role.",
    }

    match = SimpleNamespace(
        id=501,
        job_id=101,
        user_id=10,
        resume_intake_id=10,
        ats_score=89,
        role_suitability_score=90,
        evaluation_data=evaluation,
        status="completed",
        error_message=None,
        created_at=now,
        updated_at=now,
    )

    class DetailDB(FakeDB):
        def execute(self, query):
            return SimpleNamespace(
                first=lambda: (match, intake, job)
            )

    db = DetailDB([])

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db

    response = client.get("/api/v1/job-matches/501")

    assert response.status_code == 200

    data = response.json()

    assert data["candidate"]["full_name"] == "Candidate One"
    assert data["job"]["title"] == "AI Engineer"
    assert data["match"]["ats_score"] == 89
    assert data["match"]["role_suitability_score"] == 90
    assert data["evaluation"]["technical_skills_score"] == 28
    assert data["evaluation"]["matched_skills"] == ["python"]
    assert data["evaluation"]["evaluation_summary"] == (
        "Strong candidate for the role."
    )


def test_hr_cannot_access_another_hrs_evaluation(setup_api):
    client, set_user = setup_api
    set_user(make_user(10))

    class ForeignMatchDB(FakeDB):
        def execute(self, query):
            return SimpleNamespace(first=lambda: None)

    db = ForeignMatchDB([])

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db

    response = client.get("/api/v1/job-matches/999")

    assert response.status_code == 404


def test_admin_cannot_access_ai_evaluation(setup_api):
    client, set_user = setup_api
    set_user(make_user(10, role="admin"))

    response = client.get("/api/v1/job-matches/501")

    assert response.status_code == 403


def make_retry_records(status="failed", is_active=True):
    now = datetime.now(timezone.utc)

    intake = make_intake(10, 10, "Candidate One")
    intake.processing_status = "extracted"

    job = SimpleNamespace(
        id=101,
        created_by_user_id=10,
        title="AI Engineer",
        description="Build AI applications.",
        required_skills=["python"],
        minimum_experience=1.0,
        is_active=is_active,
    )

    match = SimpleNamespace(
        id=501,
        job_id=101,
        user_id=10,
        resume_intake_id=10,
        ats_score=None,
        role_suitability_score=None,
        evaluation_data=None,
        status=status,
        error_message="Previous AI evaluation failed.",
        created_at=now,
        updated_at=now,
    )

    return match, intake, job


def test_hr_can_retry_failed_job_match(setup_api, monkeypatch):
    client, set_user = setup_api
    set_user(make_user(10))

    match, intake, job = make_retry_records()

    class RetryDB(FakeDB):
        def execute(self, query):
            return SimpleNamespace(
                first=lambda: (match, intake, job)
            )

        def get(self, model, identity):
            return match

    db = RetryDB([])

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db

    def fake_evaluation(**kwargs):
        assert kwargs["resume_intake_id"] == 10
        assert kwargs["user_id"] == 10
        assert kwargs["job_id"] == 101

        match.status = "completed"
        match.ats_score = 89
        match.role_suitability_score = 90
        match.error_message = None

        return {
            "evaluated": 1,
            "failed": 0,
            "skipped": 0,
        }

    monkeypatch.setattr(
        "app.recruitment.evaluate_resume_intake_for_active_jobs",
        fake_evaluation,
    )

    response = client.post("/api/v1/job-matches/501/retry")

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "completed"
    assert data["ats_score"] == 89
    assert data["role_suitability_score"] == 90
    assert data["evaluated"] == 1


def test_completed_job_match_cannot_be_retried(
    setup_api,
    monkeypatch,
):
    client, set_user = setup_api
    set_user(make_user(10))

    match, intake, job = make_retry_records(status="completed")

    class RetryDB(FakeDB):
        def execute(self, query):
            return SimpleNamespace(
                first=lambda: (match, intake, job)
            )

    db = RetryDB([])

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db

    response = client.post("/api/v1/job-matches/501/retry")

    assert response.status_code == 409


def test_failed_match_for_closed_job_cannot_be_retried(setup_api):
    client, set_user = setup_api
    set_user(make_user(10))

    match, intake, job = make_retry_records(is_active=False)

    class RetryDB(FakeDB):
        def execute(self, query):
            return SimpleNamespace(
                first=lambda: (match, intake, job)
            )

    db = RetryDB([])

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db

    response = client.post("/api/v1/job-matches/501/retry")

    assert response.status_code == 409


def test_hr_cannot_retry_another_hrs_match(setup_api):
    client, set_user = setup_api
    set_user(make_user(10))

    class ForeignMatchDB(FakeDB):
        def execute(self, query):
            return SimpleNamespace(first=lambda: None)

    db = ForeignMatchDB([])

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db

    response = client.post("/api/v1/job-matches/999/retry")

    assert response.status_code == 404


def test_admin_cannot_retry_job_match(setup_api):
    client, set_user = setup_api
    set_user(make_user(10, role="admin"))

    db = FakeDB([])

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db

    response = client.post("/api/v1/job-matches/501/retry")

    assert response.status_code == 403

def test_hr_can_view_dashboard_summary(setup_api):
    client, set_user = setup_api
    set_user(make_user(10))

    gmail_connection = SimpleNamespace(
        gmail_address="recruitment@example.com",
        connected_at=datetime.now(timezone.utc),
    )

    class DashboardDB(FakeDB):
        def __init__(self):
            super().__init__([])
            self.count_call = 0
            self.assessment_scope_checks = 0

        def scalar(self, query):
            entity = query.column_descriptions[0]["entity"]

            if entity is GmailConnection:
                return gmail_connection

            compiled = query.compile()
            sql = str(compiled).lower()
            if "assessments" in sql:
                assert "join jobs" in sql
                assert "jobs.created_by_user_id" in sql
                assert 10 in compiled.params.values()
                self.assessment_scope_checks += 1

            self.count_call += 1

            counts = {
                1: 3, 2: 2,
                3: 5, 4: 7,
                5: 1, 6: 4, 7: 1,
                8: 2, 9: 1, 10: 1, 11: 1, 12: 1,
                13: 1, 14: 2, 15: 1, 16: 1, 17: 0,
            }

            return counts[self.count_call]
    db = DashboardDB()

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db

    response = client.get("/api/v1/dashboard/summary")

    assert response.status_code == 200

    data = response.json()

    assert data["jobs"] == {
        "total": 3,
        "active": 2,
        "closed": 1,
    }

    assert data["applicants"]["unique"] == 5
    assert data["applicants"]["resume_versions"] == 7

    assert data["matching"]["completed"] == 4
    assert data["candidates"]["assessment_pending"] == 2
    assert data["assessments"]["sent"] == 2

    assert data["gmail"]["connected"] is True
    assert data["gmail"]["gmail_address"] == (
        "recruitment@example.com"
    )
    assert db.assessment_scope_checks == 5


def test_admin_cannot_view_dashboard_summary(setup_api):
    client, set_user = setup_api
    set_user(make_user(30, role="admin"))

    response = client.get("/api/v1/dashboard/summary")

    assert response.status_code == 403


def test_unauthenticated_user_cannot_view_dashboard_summary(
    setup_api,
):
    client, set_user = setup_api

    set_user(
        HTTPException(
            status_code=401,
            detail="Authentication required",
        )
    )

    response = client.get("/api/v1/dashboard/summary")

    assert response.status_code == 401
