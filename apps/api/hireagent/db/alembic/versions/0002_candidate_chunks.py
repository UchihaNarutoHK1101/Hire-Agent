"""candidate_chunks: passages of anonymised CVs for candidate search

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-22 07:57:46.401368
"""

from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "candidate_chunks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("candidate_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("embedding", pgvector.sqlalchemy.Vector(1024), nullable=True),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name=op.f("fk_candidate_chunks_candidate_id_candidates"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_candidate_chunks")),
    )
    op.create_index(
        op.f("ix_candidate_chunks_candidate_id"), "candidate_chunks", ["candidate_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_candidate_chunks_candidate_id"), table_name="candidate_chunks")
    op.drop_table("candidate_chunks")
