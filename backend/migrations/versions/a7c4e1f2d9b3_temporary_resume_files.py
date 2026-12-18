"""Keep resume files temporarily in the database

Resumes are now held in ``resume_files`` only until processing completes, so
hosting needs no persistent disk. The full resume sections in
``resume_intakes.structured_data`` were never read and are cleared.

Revision ID: a7c4e1f2d9b3
Revises: f3a9c2d1b7e4
"""

import sqlalchemy as sa
from alembic import op

revision = "a7c4e1f2d9b3"
down_revision = "f3a9c2d1b7e4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "resume_files",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("stored_filename", sa.String(length=80), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_resume_files_stored_filename", "resume_files", ["stored_filename"], unique=True
    )
    op.execute("UPDATE resume_intakes SET structured_data = NULL")  # SQL NULL, not JSON null


def downgrade() -> None:
    op.drop_index("ix_resume_files_stored_filename", table_name="resume_files")
    op.drop_table("resume_files")
