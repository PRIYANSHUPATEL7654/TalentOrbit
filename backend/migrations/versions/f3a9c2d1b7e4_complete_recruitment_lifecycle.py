"""complete recruitment lifecycle: integrity, offers, allocation, sync health

Revision ID: f3a9c2d1b7e4
Revises: 767a80b6df5a
Create Date: 2026-12-18 15:00:00

Additive, non-destructive migration. Existing rows keep their values; every new
non-nullable column has a server default.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f3a9c2d1b7e4"
down_revision: Union[str, Sequence[str], None] = "767a80b6df5a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Jobs
    op.add_column("jobs", sa.Column("required_qualifications", sa.JSON(), nullable=True))
    op.add_column(
        "jobs",
        sa.Column("assessment_max_violations", sa.Integer(), server_default="3", nullable=False),
    )
    op.add_column("jobs", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        "ck_jobs_allocated_positions_range",
        "jobs",
        "allocated_positions >= 0 AND allocated_positions <= total_positions",
    )
    op.create_check_constraint("ck_jobs_total_positions_min", "jobs", "total_positions >= 1")

    # Candidates
    op.add_column("candidates", sa.Column("ats_evaluation_version", sa.String(length=30), nullable=True))
    op.add_column("candidates", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))

    # Gmail sync health
    op.add_column("gmail_connections", sa.Column("last_sync_started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("gmail_connections", sa.Column("last_sync_completed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("gmail_connections", sa.Column("last_sync_status", sa.String(length=30), nullable=True))
    op.add_column("gmail_connections", sa.Column("last_sync_error", sa.Text(), nullable=True))
    op.add_column("gmail_connections", sa.Column("last_sync_stats", sa.JSON(), nullable=True))
    op.add_column("gmail_connections", sa.Column("sync_locked_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "gmail_messages",
        sa.Column("processing_attempts", sa.Integer(), server_default="0", nullable=False),
    )

    # Resume intakes (content_sha256 already exists from e92cfb8268d4)
    op.add_column("resume_intakes", sa.Column("structured_data", sa.JSON(), nullable=True))

    # Job matches
    op.add_column("job_matches", sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False))

    # Assessments: integrity and delivery tracking
    op.add_column("assessments", sa.Column("violation_count", sa.Integer(), server_default="0", nullable=False))
    op.add_column("assessments", sa.Column("max_violations", sa.Integer(), server_default="3", nullable=False))
    op.add_column("assessments", sa.Column("last_violation_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("assessments", sa.Column("policy_accepted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("assessments", sa.Column("answers_saved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("assessments", sa.Column("termination_reason", sa.String(length=100), nullable=True))
    op.add_column("assessments", sa.Column("delivery_attempts", sa.Integer(), server_default="0", nullable=False))
    op.add_column("assessments", sa.Column("last_delivery_error", sa.Text(), nullable=True))

    op.create_table(
        "assessment_integrity_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("assessment_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("counted", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("violation_number", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(length=30), nullable=False),
        sa.Column("client_reported_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_assessment_integrity_events_id"), "assessment_integrity_events", ["id"], unique=False)
    op.create_index(
        op.f("ix_assessment_integrity_events_assessment_id"),
        "assessment_integrity_events",
        ["assessment_id"],
        unique=False,
    )

    op.create_table(
        "offers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("candidate_id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column("assessment_id", sa.Integer(), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("terms", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("delivery_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_delivery_error", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("position_allocated", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["candidate_id"], ["candidates.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessments.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("candidate_id", name="uq_offer_candidate"),
    )
    op.create_index(op.f("ix_offers_id"), "offers", ["id"], unique=False)
    op.create_index(op.f("ix_offers_candidate_id"), "offers", ["candidate_id"], unique=False)
    op.create_index(op.f("ix_offers_job_id"), "offers", ["job_id"], unique=False)
    op.create_index(op.f("ix_offers_assessment_id"), "offers", ["assessment_id"], unique=False)
    op.create_index(op.f("ix_offers_user_id"), "offers", ["user_id"], unique=False)
    op.create_index(op.f("ix_offers_status"), "offers", ["status"], unique=False)
    op.create_index(op.f("ix_offers_token_hash"), "offers", ["token_hash"], unique=True)


def downgrade() -> None:
    op.drop_table("offers")
    op.drop_table("assessment_integrity_events")
    for column in (
        "last_delivery_error", "delivery_attempts", "termination_reason", "answers_saved_at",
        "policy_accepted_at", "last_violation_at", "max_violations", "violation_count",
    ):
        op.drop_column("assessments", column)
    op.drop_column("job_matches", "attempt_count")
    op.drop_column("resume_intakes", "structured_data")
    op.drop_column("gmail_messages", "processing_attempts")
    for column in (
        "sync_locked_until", "last_sync_stats", "last_sync_error", "last_sync_status",
        "last_sync_completed_at", "last_sync_started_at",
    ):
        op.drop_column("gmail_connections", column)
    op.drop_column("candidates", "updated_at")
    op.drop_column("candidates", "ats_evaluation_version")
    op.drop_constraint("ck_jobs_total_positions_min", "jobs", type_="check")
    op.drop_constraint("ck_jobs_allocated_positions_range", "jobs", type_="check")
    op.drop_column("jobs", "updated_at")
    op.drop_column("jobs", "assessment_max_violations")
    op.drop_column("jobs", "required_qualifications")
