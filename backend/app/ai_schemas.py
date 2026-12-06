
from typing import Literal

from pydantic import BaseModel, Field


class ResumeEvaluation(BaseModel):
    """
    Evidence-based evaluation returned by Gemini.
    ATS category scores have fixed maximum weights.
    """

    technical_skills_score: int = Field(ge=0, le=30)
    project_experience_score: int = Field(ge=0, le=25)
    professional_experience_score: int = Field(ge=0, le=15)
    job_description_alignment_score: int = Field(ge=0, le=15)
    education_certifications_score: int = Field(ge=0, le=5)
    achievements_score: int = Field(ge=0, le=10)

    role_suitability_score: int = Field(ge=0, le=100)

    matched_skills: list[str]
    missing_skills: list[str]
    strengths: list[str]
    gaps: list[str]
    evidence: list[str]

    evaluation_summary: str

    @property
    def ats_score(self) -> int:
        """Calculate the ATS score from the six weighted categories."""
        return (
            self.technical_skills_score
            + self.project_experience_score
            + self.professional_experience_score
            + self.job_description_alignment_score
            + self.education_certifications_score
            + self.achievements_score
        )


class EmailAttachmentClassification(BaseModel):
    """AI classification of one email attachment."""

    attachment_index: int = Field(
        ge=0,
        description="Zero-based index of the attachment supplied for analysis.",
    )

    document_type: Literal[
        "resume",
        "not_resume",
        "uncertain",
    ] = Field(
        description="Whether the attachment is genuinely a candidate resume.",
    )

    confidence: float = Field(
        ge=0,
        le=1,
        description="Confidence in this attachment classification.",
    )

    reason: str = Field(
        description="Brief evidence-based explanation of the classification.",
    )


class EmailClassification(BaseModel):
    """Structured Gemini classification of an incoming Gmail message."""

    email_category: Literal[
        "candidate_application",
        "non_candidate",
        "uncertain",
    ] = Field(
        description=(
            "Whether the email is a genuine candidate job application, "
            "an ordinary non-candidate email, or uncertain."
        ),
    )

    confidence: float = Field(
        ge=0,
        le=1,
        description="Confidence in the overall email classification.",
    )

    attachments: list[EmailAttachmentClassification] = Field(
        description=(
            "Classification of every supplied attachment, using its "
            "zero-based input index. Return an empty list if there are "
            "no attachments."
        ),
    )

    requested_role_hint: str | None = Field(
        default=None,
        description=(
            "Job role explicitly mentioned by the applicant, if any. "
            "Do not invent a role."
        ),
    )

    classification_summary: str = Field(
        description="Short explanation of the email classification.",
    )
