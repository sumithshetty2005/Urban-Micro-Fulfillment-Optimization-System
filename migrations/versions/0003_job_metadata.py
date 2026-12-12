"""Persist routing fallback metadata with job state."""

import sqlalchemy as sa
from alembic import op

revision = "0003_job_metadata"
down_revision = "0002_jobs"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "jobs",
        sa.Column("metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
    )
    op.alter_column("jobs", "metadata", server_default=None)


def downgrade():
    op.drop_column("jobs", "metadata")
