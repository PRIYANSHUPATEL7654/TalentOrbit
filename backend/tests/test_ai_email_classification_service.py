
import json
from types import SimpleNamespace

import pytest

import app.ai_email_classification_service as ai_service


def sample_classification():
    return {
        "email_category": "candidate_application",
        "confidence": 0.97,
        "attachments": [
            {
                "attachment_index": 0,
                "document_type": "resume",
                "confidence": 0.98,
                "reason": "The document contains professional experience, skills and education.",
            }
        ],
        "requested_role_hint": "Python Developer",
        "classification_summary": "The sender submitted a resume for a Python Developer position.",
    }


def install_fake_gemini(monkeypatch, classification_data):
    class FakeClient:
        class Models:
            @staticmethod
            def generate_content(**kwargs):
                assert kwargs["model"]
                assert kwargs["config"].response_mime_type == "application/json"
                assert (
                    kwargs["config"].response_schema
                    == ai_service.EmailClassification
                )

                return SimpleNamespace(
                    parsed=ai_service.EmailClassification.model_validate(
                        classification_data
                    ),
                    text=json.dumps(classification_data),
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


def test_successful_candidate_email_classification(monkeypatch):
    expected = sample_classification()
    install_fake_gemini(monkeypatch, expected)

    result = ai_service.classify_gmail_email(
        sender="candidate@example.com",
        subject="Application for Python Developer",
        email_body="Please find my resume attached.",
        attachments=[
            {
                "filename": "resume.pdf",
                "text": "Python developer with FastAPI experience.",
            }
        ],
    )

    assert result.email_category == "candidate_application"
    assert result.confidence == 0.97
    assert result.attachments[0].document_type == "resume"

    assert ai_service.get_automatic_resume_attachment_indexes(
        result
    ) == [0]


def test_candidate_without_resume_is_not_automatically_processed(
    monkeypatch,
):
    expected = sample_classification()
    expected["attachments"] = []

    install_fake_gemini(monkeypatch, expected)

    result = ai_service.classify_gmail_email(
        sender="candidate@example.com",
        subject="Job application",
        email_body="I would like to apply for the developer position.",
        attachments=[],
    )

    assert result.email_category == "candidate_application"
    assert result.attachments == []

    assert ai_service.get_automatic_resume_attachment_indexes(
        result
    ) == []


def test_non_candidate_email_is_not_automatically_processed(monkeypatch):
    expected = sample_classification()
    expected["email_category"] = "non_candidate"
    expected["confidence"] = 0.99
    expected["attachments"][0]["document_type"] = "not_resume"

    install_fake_gemini(monkeypatch, expected)

    result = ai_service.classify_gmail_email(
        sender="university@example.com",
        subject="Java Certification Bootcamp",
        email_body="Join our upcoming certification programme.",
        attachments=[
            {
                "filename": "brochure.pdf",
                "text": "Java Certification Bootcamp registration details.",
            }
        ],
    )

    assert result.email_category == "non_candidate"

    assert ai_service.get_automatic_resume_attachment_indexes(
        result
    ) == []


def test_low_confidence_candidate_is_not_automatically_processed(
    monkeypatch,
):
    expected = sample_classification()
    expected["confidence"] = 0.70

    install_fake_gemini(monkeypatch, expected)

    result = ai_service.classify_gmail_email(
        sender="candidate@example.com",
        subject="Application",
        email_body="Please consider my application.",
        attachments=[
            {
                "filename": "resume.pdf",
                "text": "Resume content.",
            }
        ],
    )

    assert ai_service.get_automatic_resume_attachment_indexes(
        result
    ) == []


def test_attachment_with_low_confidence_is_not_automatically_processed(
    monkeypatch,
):
    expected = sample_classification()
    expected["attachments"][0]["confidence"] = 0.60

    install_fake_gemini(monkeypatch, expected)

    result = ai_service.classify_gmail_email(
        sender="candidate@example.com",
        subject="Application",
        email_body="My resume is attached.",
        attachments=[
            {
                "filename": "resume.pdf",
                "text": "Unclear document content.",
            }
        ],
    )

    assert ai_service.get_automatic_resume_attachment_indexes(
        result
    ) == []


def test_gemini_json_response_fallback(monkeypatch):
    expected = sample_classification()

    class FakeClient:
        class Models:
            @staticmethod
            def generate_content(**kwargs):
                return SimpleNamespace(
                    parsed=None,
                    text=json.dumps(expected),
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

    result = ai_service.classify_gmail_email(
        sender="candidate@example.com",
        subject="Application",
        email_body="Resume attached.",
        attachments=[
            {
                "filename": "resume.pdf",
                "text": "Python developer resume.",
            }
        ],
    )

    assert result.email_category == "candidate_application"


def test_missing_attachment_classification_is_rejected(monkeypatch):
    expected = sample_classification()
    expected["attachments"] = []

    install_fake_gemini(monkeypatch, expected)

    with pytest.raises(RuntimeError, match="classification failed"):
        ai_service.classify_gmail_email(
            sender="candidate@example.com",
            subject="Application",
            email_body="Resume attached.",
            attachments=[
                {
                    "filename": "resume.pdf",
                    "text": "Python developer resume.",
                }
            ],
        )


def test_gemini_failure_is_reported(monkeypatch):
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

    with pytest.raises(RuntimeError, match="classification failed"):
        ai_service.classify_gmail_email(
            sender="candidate@example.com",
            subject="Application",
            email_body="Please see attached.",
            attachments=[],
        )


def test_missing_api_key_is_rejected(monkeypatch):
    monkeypatch.setattr(
        ai_service.settings,
        "gemini_api_key",
        "",
    )

    with pytest.raises(RuntimeError, match="not configured"):
        ai_service.classify_gmail_email(
            sender="candidate@example.com",
            subject="Application",
            email_body="Resume attached.",
            attachments=[],
        )


def test_too_many_attachments_are_rejected(monkeypatch):
    monkeypatch.setattr(
        ai_service.settings,
        "gemini_api_key",
        "test-api-key",
    )

    attachments = [
        {"filename": f"document-{index}.pdf", "text": "Document"}
        for index in range(ai_service.MAX_ATTACHMENTS + 1)
    ]

    with pytest.raises(ValueError, match="maximum"):
        ai_service.classify_gmail_email(
            sender="sender@example.com",
            subject="Documents",
            email_body="See attached.",
            attachments=attachments,
        )
