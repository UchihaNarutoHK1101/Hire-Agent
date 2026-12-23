"""shortlist threshold per job, the labels it is chosen from, and the one each score used

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-23 18:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("shortlist_threshold", sa.Float(), nullable=True))
    op.add_column("applications", sa.Column("interview_label", sa.Boolean(), nullable=True))
    # Every earlier score was judged with 3.5.
    op.add_column(
        "scores",
        sa.Column("shortlist_threshold", sa.Float(), server_default="3.5", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("scores", "shortlist_threshold")
    op.drop_column("applications", "interview_label")
    op.drop_column("jobs", "shortlist_threshold")
