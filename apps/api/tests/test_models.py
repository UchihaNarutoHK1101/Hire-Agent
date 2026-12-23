"""Model metadata matches PLAN.md "Data model" (no DB needed)."""

from hireagent.db.models import EMBEDDING_DIM, ApplicationStage, Base

EXPECTED_TABLES = {
    "jobs",
    "candidates",
    "applications",
    "scores",
    "interviews",
    "email_drafts",
    "approvals",
    "audit_logs",
    "candidate_chunks",
    "score_examples",
}


def test_tables() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_application_stages() -> None:
    assert [s.value for s in ApplicationStage] == [
        "new",
        "parsed",
        "scored",
        "shortlisted",
        "scheduled",
        "rejected",
        "hired",
    ]


def test_candidate_embedding_dim() -> None:
    col = Base.metadata.tables["candidates"].c.embedding
    assert col.type.dim == EMBEDDING_DIM
