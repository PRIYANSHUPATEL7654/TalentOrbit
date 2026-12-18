"""
End-to-end recruitment lifecycle and failure-scenario tests.

HR creates a job -> resume arrives in Gmail -> sync detects it -> resume is
extracted -> ATS evaluation -> assessment invitation -> candidate completes the
assessment -> server scores it -> offer is generated and delivered -> candidate
accepts -> position is allocated -> dashboard and reports reflect it.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import (
    Assessment,
    AssessmentIntegrityEvent,
    Candidate,
    GmailAttachment,
    Job,
    JobMatch,
    Offer,
    RecruitmentApplicant,
    ResumeIntake,
)
from tests.lifecycle_support import (  # noqa: F401 - pytest fixture
    CORRECT_OPTION,
    OTHER_HR_USER_ID,
    apply,
    create_job,
    lifecycle,
    make_docx,
    resume_text,
)


def sync(env):
    response = env.client.post("/api/v1/gmail/sync")
    assert response.status_code == 200, response.text
    return response.json()


def all_correct(count):
    return {str(i): CORRECT_OPTION for i in range(count)}


def invite_and_start(env, job_overrides=None):
    job = create_job(env.client, **(job_overrides or {}))
    apply(env.gmail, "Alice Sharma", "alice@example.com")
    sync(env)
    token = env.gmail.sent_links("assessment")[-1]
    started = env.client.post(
        f"/api/v1/assessments/{token}/start", json={"accept_policy": True}
    )
    assert started.status_code == 200, started.text
    return job, token


# ---------------------------------------------------------------------------
# Complete journey
# ---------------------------------------------------------------------------


def test_complete_recruitment_journey(lifecycle):
    env = lifecycle
    job = create_job(env.client)

    apply(env.gmail, "Alice Sharma", "alice@example.com")
    result = sync(env)

    assert result["new_messages_registered"] == 1
    assert result["resumes_processed"] == 1
    assert result["matches_evaluated"] == 1

    # Invitation delivered with a secure, unguessable link.
    invitations = [m for m in env.gmail.sent if "Assessment Invitation" in m["subject"]]
    assert len(invitations) == 1
    assert invitations[0]["to"] == "alice@example.com"
    token = env.gmail.sent_links("assessment")[0]
    assert len(token) >= 40

    # Candidate-safe payload: no correct answers or explanations leak.
    view = env.client.get(f"/api/v1/assessments/{token}")
    assert view.status_code == 200
    body = view.json()
    assert body["question_count"] == 5
    assert body["integrity_policy"]["max_violations"] == 3
    assert "correct_option" not in str(body)
    assert "explanation" not in str(body)

    # Starting without accepting the integrity policy is refused.
    refused = env.client.post(f"/api/v1/assessments/{token}/start", json={})
    assert refused.status_code == 422

    started = env.client.post(
        f"/api/v1/assessments/{token}/start", json={"accept_policy": True}
    )
    assert started.status_code == 200
    assert started.json()["remaining_seconds"] == 30 * 60

    warning = env.client.post(
        f"/api/v1/assessments/{token}/integrity-events",
        json={"event_type": "tab_hidden"},
    )
    assert warning.json()["action"] == "warning"

    submitted = env.client.post(
        f"/api/v1/assessments/{token}/submit", json={"answers": all_correct(5)}
    )
    assert submitted.status_code == 200
    assert submitted.json()["score"] == 100
    assert submitted.json()["passed"] is True

    # Offer generated and delivered automatically; no position allocated yet.
    offer_tokens = env.gmail.sent_links("offer")
    assert len(offer_tokens) == 1
    with env.Session() as db:
        offer = db.scalar(select(Offer))
        assert offer.status == "sent"
        assert offer.position_allocated is False
        assert db.get(Job, job["id"]).allocated_positions == 0

    offer_view = env.client.get(f"/api/v1/offers/{offer_tokens[0]}")
    assert offer_view.status_code == 200
    assert offer_view.json()["job_title"] == "Backend Engineer"

    accepted = env.client.post(f"/api/v1/offers/{offer_tokens[0]}/accept")
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["position_allocated"] is True

    with env.Session() as db:
        assert db.get(Job, job["id"]).allocated_positions == 1
        candidate = db.scalar(select(Candidate))
        assert candidate.status == "hired"

    summary = env.client.get("/api/v1/dashboard/summary").json()
    assert summary["jobs"]["total"] == 1
    assert summary["positions"] == {"total": 1, "allocated": 1, "available": 0}
    assert summary["applicants"]["unique"] == 1
    assert summary["matching"]["ats_qualified"] == 1
    assert summary["assessments"]["invited"] == 1
    assert summary["assessments"]["passed"] == 1
    assert summary["offers"]["accepted"] == 1
    assert summary["conversion"]["offer_acceptance_rate"] == 100.0
    assert summary["gmail"]["last_sync_status"] == "completed"

    report = env.client.get("/api/v1/reports/pipeline.csv")
    assert report.status_code == 200
    assert report.headers["content-type"].startswith("text/csv")
    assert "alice@example.com" in report.text
    assert "hired" in report.text


# ---------------------------------------------------------------------------
# Intake and duplicates
# ---------------------------------------------------------------------------


def test_duplicate_resume_is_not_reprocessed_or_reevaluated(lifecycle):
    env = lifecycle
    create_job(env.client)
    content = make_docx(resume_text("Alice Sharma", "alice@example.com"))

    apply(env.gmail, "Alice Sharma", "alice@example.com", content=content)
    sync(env)
    apply(env.gmail, "Alice Sharma", "alice@example.com", content=content)
    sync(env)

    with env.Session() as db:
        assert len(db.scalars(select(ResumeIntake)).all()) == 1
        assert len(db.scalars(select(Candidate)).all()) == 1
        statuses = sorted(a.processing_status for a in db.scalars(select(GmailAttachment)))
        assert statuses == ["completed", "duplicate"]

    assert env.gemini.evaluation_calls == 1
    assert env.gemini.classification_calls == 1  # follow-up skipped Gemini
    invitations = [m for m in env.gmail.sent if "Assessment Invitation" in m["subject"]]
    assert len(invitations) == 1


def test_updated_resume_updates_candidate_without_new_assessment(lifecycle):
    env = lifecycle
    create_job(env.client)
    apply(env.gmail, "Alice Sharma", "alice@example.com")
    sync(env)

    apply(env.gmail, "Alice Sharma", "alice@example.com", extra="New: Kubernetes certification")
    sync(env)

    with env.Session() as db:
        intakes = db.scalars(select(ResumeIntake).order_by(ResumeIntake.id)).all()
        candidates = db.scalars(select(Candidate)).all()
        assert len(intakes) == 2
        assert len(candidates) == 1
        assert candidates[0].resume_intake_id == intakes[1].id
        assert candidates[0].status == "assessment_invited"
        assert len(db.scalars(select(Assessment)).all()) == 1
        assert len(db.scalars(select(RecruitmentApplicant)).all()) == 1

    assert env.gemini.evaluation_calls == 2  # updated resume re-evaluated
    assert env.gemini.generation_calls == 1


def test_invalid_document_is_isolated_and_reported(lifecycle):
    env = lifecycle
    create_job(env.client)
    env.gmail.add_message(
        sender="Bob <bob@example.com>",
        attachments=[("resume.pdf", b"not really a pdf")],
    )
    apply(env.gmail, "Alice Sharma", "alice@example.com")

    result = sync(env)

    assert result["resumes_processed"] == 1
    with env.Session() as db:
        assert len(db.scalars(select(Candidate)).all()) == 1


def test_messages_before_activation_cutoff_are_ignored(lifecycle):
    env = lifecycle
    create_job(env.client)
    env.gmail.add_message(
        sender="Old <old@example.com>",
        attachments=[("cv.docx", make_docx(resume_text("Old Person", "old@example.com")))],
        received_at=datetime(2019, 1, 1, tzinfo=timezone.utc),
    )

    result = sync(env)

    assert result["new_messages_registered"] == 0
    assert result["skipped_before_cutoff"] == 1


def test_low_ats_score_creates_no_candidate_and_no_invitation(lifecycle):
    env = lifecycle
    create_job(env.client)
    env.gemini.category_scores = {key: 1 for key in env.gemini.category_scores}

    apply(env.gmail, "Alice Sharma", "alice@example.com")
    sync(env)

    with env.Session() as db:
        match = db.scalar(select(JobMatch))
        assert match.ats_score == 6
        assert match.evaluation_data["evaluation_version"] == "ats-rubric-v2"
        assert db.scalar(select(Candidate)) is None
    assert env.gmail.sent == []


def test_no_invitation_when_job_has_no_vacancy(lifecycle):
    env = lifecycle
    job = create_job(env.client)
    with env.Session() as db:
        db.get(Job, job["id"]).allocated_positions = 1
        db.commit()

    apply(env.gmail, "Alice Sharma", "alice@example.com")
    sync(env)

    with env.Session() as db:
        assert db.scalar(select(Candidate)).status == "no_vacancy"
        assert db.scalar(select(Assessment)) is None
    assert env.gmail.sent == []


# ---------------------------------------------------------------------------
# External service failures
# ---------------------------------------------------------------------------


def test_gemini_outage_is_recovered_on_next_sync(lifecycle):
    env = lifecycle
    create_job(env.client)
    env.gemini.evaluation_available = False

    apply(env.gmail, "Alice Sharma", "alice@example.com")
    sync(env)

    with env.Session() as db:
        assert db.scalar(select(JobMatch)).status == "failed"
        assert db.scalar(select(ResumeIntake)).processing_status == "extracted"
        assert db.scalar(select(Candidate)) is None

    env.gemini.evaluation_available = True
    result = sync(env)

    assert result["recovery"]["evaluations_retried"] == 1
    with env.Session() as db:
        assert db.scalar(select(JobMatch)).status == "completed"
        assert db.scalar(select(Candidate)).status == "assessment_invited"


def test_invitation_email_failure_is_retried_without_regenerating(lifecycle):
    env = lifecycle
    create_job(env.client)
    env.gmail.fail_send = True

    apply(env.gmail, "Alice Sharma", "alice@example.com")
    sync(env)

    with env.Session() as db:
        assessment = db.scalar(select(Assessment))
        assert assessment.status == "created"
        assert assessment.delivery_attempts == 1
        assert db.scalar(select(Candidate)).status == "assessment_pending"

    env.gmail.fail_send = False
    sync(env)

    with env.Session() as db:
        assert db.scalar(select(Assessment)).status == "sent"
        assert len(db.scalars(select(Assessment)).all()) == 1
    assert env.gemini.generation_calls == 1
    assert len(env.gmail.sent_links("assessment")) == 1


def test_offer_email_failure_keeps_offer_and_retries(lifecycle):
    env = lifecycle
    _, token = invite_and_start(env)
    env.gmail.fail_send = True

    submitted = env.client.post(
        f"/api/v1/assessments/{token}/submit", json={"answers": all_correct(5)}
    )
    assert submitted.status_code == 200

    with env.Session() as db:
        offer = db.scalar(select(Offer))
        assert offer.status == "pending_delivery"
        assert offer.delivery_attempts == 1

    env.gmail.fail_send = False
    result = sync(env)

    assert result["recovery"]["offers_delivered"] == 1
    with env.Session() as db:
        offers = db.scalars(select(Offer)).all()
        assert len(offers) == 1
        assert offers[0].status == "sent"
    assert len(env.gmail.sent_links("offer")) == 1


def test_gmail_outage_records_failed_sync_and_releases_lock(lifecycle):
    env = lifecycle
    env.gmail.fail_list = True

    response = env.client.post("/api/v1/gmail/sync")
    assert response.status_code == 502

    status = env.client.get("/api/v1/gmail/status").json()
    assert status["last_sync_status"] == "failed"
    assert "retried" in status["last_sync_error"]

    env.gmail.fail_list = False
    assert env.client.post("/api/v1/gmail/sync").status_code == 200


# ---------------------------------------------------------------------------
# Assessment timer and integrity
# ---------------------------------------------------------------------------


def test_refresh_keeps_timer_saved_answers_and_violations(lifecycle):
    env = lifecycle
    _, token = invite_and_start(env)

    env.client.put(f"/api/v1/assessments/{token}/answers", json={"answers": {"0": 1, "1": 3}})
    env.client.post(f"/api/v1/assessments/{token}/integrity-events", json={"event_type": "window_blur"})

    restarted = env.client.post(
        f"/api/v1/assessments/{token}/start", json={"accept_policy": True}
    )
    assert restarted.status_code == 200

    view = env.client.get(f"/api/v1/assessments/{token}").json()
    assert view["status"] == "started"
    assert view["saved_answers"] == {"0": 1, "1": 3}
    assert view["integrity_policy"]["violation_count"] == 1
    assert 0 < view["remaining_seconds"] <= 30 * 60


def test_violation_policy_warns_then_terminates_as_fail(lifecycle):
    env = lifecycle
    _, token = invite_and_start(env)
    url = f"/api/v1/assessments/{token}/integrity-events"

    first = env.client.post(url, json={"event_type": "tab_hidden"}).json()
    # The blur that accompanies the same tab switch is not counted twice.
    duplicate = env.client.post(url, json={"event_type": "window_blur"}).json()

    with env.Session() as db:
        assessment = db.scalar(select(Assessment))
        assessment.last_violation_at = datetime.now(timezone.utc) - timedelta(seconds=30)
        db.commit()
    second = env.client.post(url, json={"event_type": "fullscreen_exit"}).json()

    with env.Session() as db:
        assessment = db.scalar(select(Assessment))
        assessment.last_violation_at = datetime.now(timezone.utc) - timedelta(seconds=30)
        db.commit()
    third = env.client.post(
        url, json={"event_type": "tab_hidden", "answers": all_correct(5)}
    ).json()

    assert first["action"] == "warning"
    assert duplicate["action"] == "ignored_duplicate"
    assert second["action"] == "final_warning"
    assert third["action"] == "terminated"

    with env.Session() as db:
        assessment = db.scalar(select(Assessment))
        assert assessment.status == "terminated"
        assert assessment.score == 100  # latest valid answers were saved
        assert assessment.passed is False  # but termination never passes
        assert db.scalar(select(Candidate)).status == "assessment_terminated"
        assert db.scalar(select(Offer)) is None
        events = db.scalars(select(AssessmentIntegrityEvent)).all()
        assert len(events) == 4
        assert sum(1 for e in events if e.counted) == 3

    late_submit = env.client.post(
        f"/api/v1/assessments/{token}/submit", json={"answers": all_correct(5)}
    )
    assert late_submit.status_code == 409


def test_repeated_submission_is_rejected(lifecycle):
    env = lifecycle
    _, token = invite_and_start(env)
    url = f"/api/v1/assessments/{token}/submit"

    assert env.client.post(url, json={"answers": {"0": 0}}).status_code == 200
    second = env.client.post(url, json={"answers": all_correct(5)})
    assert second.status_code == 409
    with env.Session() as db:
        assert db.scalar(select(Assessment)).passed is False


def test_expired_link_is_finalized_with_saved_answers(lifecycle):
    env = lifecycle
    _, token = invite_and_start(env)
    env.client.put(f"/api/v1/assessments/{token}/answers", json={"answers": {"0": 0}})

    with env.Session() as db:
        assessment = db.scalar(select(Assessment))
        assessment.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()

    view = env.client.get(f"/api/v1/assessments/{token}")
    assert view.status_code == 409
    late = env.client.post(
        f"/api/v1/assessments/{token}/submit", json={"answers": all_correct(5)}
    )
    assert late.status_code == 409

    with env.Session() as db:
        assessment = db.scalar(select(Assessment))
        assert assessment.status == "expired"
        assert assessment.passed is False


def test_unknown_assessment_token_is_not_found(lifecycle):
    assert lifecycle.client.get("/api/v1/assessments/not-a-real-token").status_code == 404


# ---------------------------------------------------------------------------
# Offers and allocation
# ---------------------------------------------------------------------------


def _passed_offer_tokens(env, people, total_positions):
    create_job(env.client, total_positions=total_positions)
    for name, address in people:
        apply(env.gmail, name, address)
    sync(env)
    for token in env.gmail.sent_links("assessment"):
        env.client.post(f"/api/v1/assessments/{token}/start", json={"accept_policy": True})
        env.client.post(f"/api/v1/assessments/{token}/submit", json={"answers": all_correct(5)})
    return env.gmail.sent_links("offer")


def test_accepting_twice_allocates_only_once(lifecycle):
    env = lifecycle
    (token,) = _passed_offer_tokens(env, [("Alice Sharma", "alice@example.com")], 2)

    assert env.client.post(f"/api/v1/offers/{token}/accept").status_code == 200
    again = env.client.post(f"/api/v1/offers/{token}/accept")
    assert again.status_code == 200
    rejected_after = env.client.post(f"/api/v1/offers/{token}/reject")
    assert rejected_after.status_code == 409

    with env.Session() as db:
        assert db.scalar(select(Job)).allocated_positions == 1


def test_last_position_cannot_be_allocated_twice(lifecycle):
    env = lifecycle
    tokens = _passed_offer_tokens(
        env,
        [("Alice Sharma", "alice@example.com"), ("Ravi Patel", "ravi@example.com")],
        total_positions=2,
    )
    assert len(tokens) == 2

    with env.Session() as db:
        db.scalar(select(Job)).total_positions = 1  # HR reduced the opening
        db.commit()

    first = env.client.post(f"/api/v1/offers/{tokens[0]}/accept")
    second = env.client.post(f"/api/v1/offers/{tokens[1]}/accept")

    assert first.status_code == 200
    assert second.status_code == 409
    with env.Session() as db:
        assert db.scalar(select(Job)).allocated_positions == 1
        statuses = sorted(o.status for o in db.scalars(select(Offer)))
        assert statuses == ["accepted", "position_unavailable"]


def test_offer_rejection_and_expiry(lifecycle):
    env = lifecycle
    tokens = _passed_offer_tokens(
        env,
        [("Alice Sharma", "alice@example.com"), ("Ravi Patel", "ravi@example.com")],
        total_positions=2,
    )

    assert env.client.post(f"/api/v1/offers/{tokens[0]}/reject").status_code == 200

    with env.Session() as db:
        offer = db.scalars(select(Offer).order_by(Offer.id)).all()[1]
        offer.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
        db.commit()

    expired = env.client.post(f"/api/v1/offers/{tokens[1]}/accept")
    assert expired.status_code == 409
    with env.Session() as db:
        assert sorted(o.status for o in db.scalars(select(Offer))) == ["expired", "rejected"]
        assert db.scalar(select(Job)).allocated_positions == 0


# ---------------------------------------------------------------------------
# Job management and data ownership
# ---------------------------------------------------------------------------


def test_job_defaults_validation_and_lifecycle(lifecycle):
    env = lifecycle
    job = env.client.post("/api/v1/jobs", json={
        "title": "Data Analyst",
        "description": "Analyse recruitment data and build dashboards.",
        "required_skills": ["SQL"],
    }).json()["job"]
    assert job["ats_min_score"] == 70
    assert job["assessment_pass_score"] == 70
    assert job["assessment_question_count"] == 45
    assert job["assessment_duration_minutes"] == 60

    bad = env.client.post("/api/v1/jobs", json={
        "title": "X Role", "description": "Valid description here.",
        "required_skills": ["SQL"], "salary_min": 10, "salary_max": 5,
    })
    assert bad.status_code == 422

    unknown = env.client.post("/api/v1/jobs", json={
        "title": "X Role", "description": "Valid description here.",
        "required_skills": ["SQL"], "allocated_positions": 5,
    })
    assert unknown.status_code == 422

    closed = env.client.patch(f"/api/v1/jobs/{job['id']}", json={"is_active": False})
    assert closed.json()["job"]["is_active"] is False

    assert env.client.delete(f"/api/v1/jobs/{job['id']}").status_code == 200
    assert env.client.get(f"/api/v1/jobs/{job['id']}").status_code == 404


def test_positions_cannot_drop_below_allocated_and_history_blocks_delete(lifecycle):
    env = lifecycle
    (token,) = _passed_offer_tokens(env, [("Alice Sharma", "alice@example.com")], 2)
    env.client.post(f"/api/v1/offers/{token}/accept")
    job_id = env.client.get("/api/v1/jobs").json()[0]["id"]

    shrink = env.client.patch(f"/api/v1/jobs/{job_id}", json={"total_positions": 0})
    assert shrink.status_code == 422
    with env.Session() as db:
        db.get(Job, job_id).total_positions = 1
        db.commit()
    assert env.client.patch(f"/api/v1/jobs/{job_id}", json={"total_positions": 1}).status_code == 200

    assert env.client.delete(f"/api/v1/jobs/{job_id}").status_code == 409


def test_other_hr_cannot_access_jobs_candidates_or_reports(lifecycle):
    env = lifecycle
    _passed_offer_tokens(env, [("Alice Sharma", "alice@example.com")], 1)
    job_id = env.client.get("/api/v1/jobs").json()[0]["id"]

    env.current_user["id"] = OTHER_HR_USER_ID

    assert env.client.get("/api/v1/jobs").json() == []
    assert env.client.get(f"/api/v1/jobs/{job_id}").status_code == 404
    assert env.client.patch(f"/api/v1/jobs/{job_id}", json={"is_active": False}).status_code == 404
    assert env.client.get("/api/v1/candidates").json() == []
    assert env.client.get(f"/api/v1/candidates?job_id={job_id}").status_code == 404
    assert env.client.get("/api/v1/offers").json() == []
    assert "alice@example.com" not in env.client.get("/api/v1/reports/pipeline.csv").text
    summary = env.client.get("/api/v1/dashboard/summary").json()
    assert summary["candidates"]["total"] == 0


def test_dashboard_empty_state(lifecycle):
    summary = lifecycle.client.get("/api/v1/dashboard/summary").json()
    assert summary["jobs"]["total"] == 0
    assert summary["conversion"]["assessment_pass_rate"] is None
    assert summary["gmail"]["connected"] is True
    assert summary["gmail"]["can_send"] is True


def test_csv_export_neutralizes_formula_injection(lifecycle):
    env = lifecycle
    create_job(env.client, title="=HYPERLINK(evil)")
    report = env.client.get("/api/v1/reports/jobs.csv")
    assert "'=HYPERLINK(evil)" in report.text
