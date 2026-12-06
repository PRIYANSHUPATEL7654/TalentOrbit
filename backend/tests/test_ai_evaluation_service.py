import json
from types import SimpleNamespace

import pytest

import app.ai_evaluation_service as ai_service


def sample_evaluation():
    return {
        "technical_skills_score": 25,
        "project_experience_score": 20,
        "professional_experience_score": 10,
        "job_description_alignment_score": 13,
        "education_certifications_score": 4,
        "achievements_score": 8,
        "role_suitability_score": 85,
        "matched_skills": ["Python", "FastAPI"],
        "missing_skills": ["Docker"],
        "strengths": ["Relevant backend development projects"],
        "gaps": ["Docker experience not demonstrated"],
        "evidence": [
            "Resume describes Python and FastAPI projects."
        ],
        "evaluation_summary": (
            "The candidate demonstrates strong backend development "
            "skills with some relevant experience gaps."
        ),
    }


def test_successful_gemini_evaluation(monkeypatch):
    expected_data = sample_evaluation()

    class FakeClient:
        class Models:
            @staticmethod
            def generate_content(**kwargs):
                assert kwargs["model"]
                assert "Python" in kwargs["contents"]
                assert kwargs["config"].response_mime_type == "application/json"
                assert kwargs["config"].response_schema == ai_service.ResumeEvaluation

                return SimpleNamespace(
                    parsed=ai_service.ResumeEvaluation.model_validate(
                        expected_data
                    ),
                    text=json.dumps(expected_data),
                )

        models = Models()

    monkeypatch.setattr(
        ai_service.genai,
        "Client",
        lambda **kwargs: FakeClient(),
    )

    monkeypatch.setattr(
        ai_service.settings,
        "gemini_api_key",
        "test-api-key",
    )

    result = ai_service.evaluate_resume_for_job(
        resume_text="Python and FastAPI backend developer.",
        job_title="Python Developer",
        job_description="Develop backend APIs.",
        required_skills=["Python", "FastAPI"],
        minimum_experience=1,
    )

    assert result.ats_score == 80
    assert result.role_suitability_score == 85
    assert result.matched_skills == ["Python", "FastAPI"]


def test_json_response_fallback(monkeypatch):
    expected_data = sample_evaluation()

    class FakeClient:
        class Models:
            @staticmethod
            def generate_content(**kwargs):
                return SimpleNamespace(
                    parsed=None,
                    text=json.dumps(expected_data),
                )

        models = Models()

    monkeypatch.setattr(
        ai_service.genai,
        "Client",
        lambda **kwargs: FakeClient(),
    )

    monkeypatch.setattr(
        ai_service.settings,
        "gemini_api_key",
        "test-api-key",
    )

    result = ai_service.evaluate_resume_for_job(
        resume_text="Python developer with FastAPI projects.",
        job_title="Python Developer",
        job_description="Develop backend APIs.",
        required_skills=["Python"],
        minimum_experience=1,
    )

    assert result.ats_score == 80
    assert result.role_suitability_score == 85


def test_gemini_api_failure_is_reported(monkeypatch):
    class FakeClient:
        class Models:
            @staticmethod
            def generate_content(**kwargs):
                raise ValueError("Simulated Gemini API failure")

        models = Models()

    monkeypatch.setattr(
        ai_service.genai,
        "Client",
        lambda **kwargs: FakeClient(),
    )

    monkeypatch.setattr(
        ai_service.settings,
        "gemini_api_key",
        "test-api-key",
    )

    with pytest.raises(RuntimeError, match="can be retried"):
        ai_service.evaluate_resume_for_job(
            resume_text="Python developer.",
            job_title="Python Developer",
            job_description="Develop backend APIs.",
            required_skills=["Python"],
            minimum_experience=1,
        )


def test_empty_resume_is_rejected(monkeypatch):
    monkeypatch.setattr(
        ai_service.settings,
        "gemini_api_key",
        "test-api-key",
    )

    with pytest.raises(ValueError, match="Resume text cannot be empty"):
        ai_service.evaluate_resume_for_job(
            resume_text=" ",
            job_title="Python Developer",
            job_description="Develop backend APIs.",
            required_skills=["Python"],
            minimum_experience=1,
        )


def test_missing_api_key_is_rejected(monkeypatch):
    monkeypatch.setattr(
        ai_service.settings,
        "gemini_api_key",
        "",
    )

    with pytest.raises(RuntimeError, match="not configured"):
        ai_service.evaluate_resume_for_job(
            resume_text="Python developer.",
            job_title="Python Developer",
            job_description="Develop backend APIs.",
            required_skills=["Python"],
            minimum_experience=1,
        )
