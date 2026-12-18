
"""add job owner

Revision ID: ab611814b70a
Revises: 8d8658b9ea8f
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "ab611814b70a"
down_revision: Union[str, Sequence[str], None] = "8d8658b9ea8f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add HR ownership to existing and future jobs."""

    # Confirm that user ID 3 is the active HR account selected for migration.
    connection = op.get_bind()

    # Existing jobs (if any) are assigned to user ID 3, the active HR account
    # selected when this migration was first written. A clean database has no
    # jobs, so the ownership check is only required when jobs already exist.
    existing_jobs = connection.execute(
        sa.text("SELECT COUNT(*) FROM jobs")
    ).scalar()

    if existing_jobs:
        hr_user = connection.execute(
            sa.text(
                "SELECT role, is_active FROM users WHERE id = :user_id"
            ),
            {"user_id": 3},
        ).first()

        if hr_user is None or hr_user.role != "hr" or not hr_user.is_active:
            raise RuntimeError(
                "Migration stopped: user ID 3 is not an active HR account."
            )

    # First add the column as nullable so existing jobs remain valid.
    op.add_column(
        "jobs",
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
    )

    # Assign both existing test jobs to the selected HR account.
    connection.execute(
        sa.text(
            "UPDATE jobs SET created_by_user_id = :user_id"
        ),
        {"user_id": 3},
    )

    # Make ownership mandatory for every job.
    op.alter_column(
        "jobs",
        "created_by_user_id",
        existing_type=sa.Integer(),
        nullable=False,
    )

    # Add index and named foreign key.
    op.create_index(
        "ix_jobs_created_by_user_id",
        "jobs",
        ["created_by_user_id"],
        unique=False,
    )

    op.create_foreign_key(
        "fk_jobs_created_by_user_id_users",
        "jobs",
        "users",
        ["created_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    """Remove HR ownership from jobs."""

    op.drop_constraint(
        "fk_jobs_created_by_user_id_users",
        "jobs",
        type_="foreignkey",
    )

    op.drop_index(
        "ix_jobs_created_by_user_id",
        table_name="jobs",
    )

    op.drop_column("jobs", "created_by_user_id")
