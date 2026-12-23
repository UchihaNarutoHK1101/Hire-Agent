"""SQLAlchemy 2 models: the 8 tables in PLAN.md "Data model" (HA-03) and two later ones.

jobs, candidates, applications, scores, interviews, email_drafts, approvals, audit_logs;
candidate_chunks (search) and score_examples (HA-37).
LangGraph's PostgresSaver creates its own checkpoint tables; they are not modelled here.
"""

import enum
import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# bge-m3 (PLAN.md, embedding model) outputs 1024-dim vectors.
EMBEDDING_DIM = 1024

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


# Created and migrated by LangGraph's PostgresSaver.setup(), not by Alembic.
LANGGRAPH_TABLES = frozenset(
    {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"}
)


def include_object(
    obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any
) -> bool:
    """Alembic filter: ignore LangGraph's checkpoint tables in autogenerate."""
    return not (type_ == "table" and name in LANGGRAPH_TABLES)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {dict[str, Any]: JSONB, list[Any]: JSONB}


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _enum(cls: type[enum.Enum], name: str) -> Enum:
    return Enum(cls, name=name, values_callable=lambda e: [m.value for m in e])


class JobStatus(enum.StrEnum):
    DRAFT = "draft"
    OPEN = "open"
    CLOSED = "closed"


class ApplicationStage(enum.StrEnum):
    NEW = "new"
    PARSED = "parsed"
    SCORED = "scored"
    SHORTLISTED = "shortlisted"
    SCHEDULED = "scheduled"
    REJECTED = "rejected"
    HIRED = "hired"


class InterviewStatus(enum.StrEnum):
    PROPOSED = "proposed"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


class EmailKind(enum.StrEnum):
    INVITE = "invite"
    REJECT = "reject"
    FOLLOW_UP = "follow_up"


class EmailStatus(enum.StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    SENT = "sent"
    DISCARDED = "discarded"


class ApprovalStatus(enum.StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EDITED = "edited"


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = _uuid_pk()
    title: Mapped[str] = mapped_column(String(255))
    jd_text: Mapped[str] = mapped_column(Text)
    # List of criteria {name, weight, description, must_have}.
    rubric: Mapped[list[Any]] = mapped_column(default=list, server_default="[]")
    # Total needed to be shortlisted, calibrated from labels (HA-38). Null: DEFAULT_SHORTLIST.
    shortlist_threshold: Mapped[float | None] = mapped_column(Float)
    status: Mapped[JobStatus] = mapped_column(
        _enum(JobStatus, "job_status"), default=JobStatus.DRAFT, server_default="draft"
    )
    created_at: Mapped[datetime] = _created_at()

    applications: Mapped[list["Application"]] = relationship(back_populates="job")


class Candidate(Base):
    __tablename__ = "candidates"
    __table_args__ = (
        Index(
            "ix_candidates_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    full_name: Mapped[str | None] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(64))
    raw_file_url: Mapped[str | None] = mapped_column(Text)
    raw_text: Mapped[str | None] = mapped_column(Text)
    # ParsedCV schema; PII is stripped before anything is sent to the Matcher.
    parsed: Mapped[dict[str, Any] | None] = mapped_column()
    # Of the whole anonymised CV: finds similar CVs (services/examples.py). Null when the
    # embedding model was unavailable.
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    injection_flag: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = _created_at()

    applications: Mapped[list["Application"]] = relationship(back_populates="candidate")


class CandidateChunk(Base):
    """One passage of an anonymised CV, for candidate search (services/search.py)."""

    __tablename__ = "candidate_chunks"

    id: Mapped[uuid.UUID] = _uuid_pk()
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidates.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    # Null when the embedding model was unavailable: still found by keyword.
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[uuid.UUID] = _uuid_pk()
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidates.id", ondelete="CASCADE"), index=True
    )
    stage: Mapped[ApplicationStage] = mapped_column(
        _enum(ApplicationStage, "application_stage"),
        default=ApplicationStage.NEW,
        server_default="new",
    )
    # The recruiter's label for calibrating the job's threshold: worth an interview or not.
    interview_label: Mapped[bool | None] = mapped_column(Boolean)
    # [{criterion, question}] for the interviewer, never sent to the candidate (HA-41).
    interview_questions: Mapped[list[Any] | None] = mapped_column()
    # Links to the LangGraph checkpoint thread.
    thread_id: Mapped[str | None] = mapped_column(String(255), unique=True)

    job: Mapped[Job] = relationship(back_populates="applications")
    candidate: Mapped[Candidate] = relationship(back_populates="applications")


class Score(Base):
    __tablename__ = "scores"

    id: Mapped[uuid.UUID] = _uuid_pk()
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    total: Mapped[float] = mapped_column(Float)
    shortlist_threshold: Mapped[float] = mapped_column(Float, server_default="3.5")
    # {criterion: {score, evidence, reasoning}}
    per_criterion: Mapped[dict[str, Any]] = mapped_column()
    model: Mapped[str] = mapped_column(String(128))
    prompt_version: Mapped[str] = mapped_column(String(64))
    bias_check: Mapped[dict[str, Any] | None] = mapped_column()
    created_at: Mapped[datetime] = _created_at()


class ScoreExample(Base):
    """A CV as the reviewer scored it, shown to the Matcher next to similar CVs (HA-37)."""

    __tablename__ = "score_examples"

    id: Mapped[uuid.UUID] = _uuid_pk()
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    # One per application: a later correction replaces the earlier one.
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), unique=True
    )
    cv_text: Mapped[str] = mapped_column(Text)  # anonymised
    scores: Mapped[dict[str, Any]] = mapped_column()  # {criterion: 0..5}
    verdict: Mapped[str | None] = mapped_column(String(16))  # shortlist | reject
    reason: Mapped[str | None] = mapped_column(Text)
    reviewer: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = _created_at()


class Interview(Base):
    __tablename__ = "interviews"

    id: Mapped[uuid.UUID] = _uuid_pk()
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    calendar_event_id: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[InterviewStatus] = mapped_column(
        _enum(InterviewStatus, "interview_status"),
        default=InterviewStatus.PROPOSED,
        server_default="proposed",
    )


class EmailDraft(Base):
    __tablename__ = "email_drafts"

    id: Mapped[uuid.UUID] = _uuid_pk()
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[EmailKind] = mapped_column(_enum(EmailKind, "email_kind"))
    subject: Mapped[str] = mapped_column(String(998))
    body: Mapped[str] = mapped_column(Text)
    # Only sent when status = approved.
    status: Mapped[EmailStatus] = mapped_column(
        _enum(EmailStatus, "email_status"), default=EmailStatus.DRAFT, server_default="draft"
    )


class Approval(Base):
    __tablename__ = "approvals"

    id: Mapped[uuid.UUID] = _uuid_pk()
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    action_type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column()
    status: Mapped[ApprovalStatus] = mapped_column(
        _enum(ApprovalStatus, "approval_status"),
        default=ApprovalStatus.PENDING,
        server_default="pending",
        index=True,
    )
    reviewer: Mapped[str | None] = mapped_column(String(255))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    comment: Mapped[str | None] = mapped_column(Text)


class AuditLog(Base):
    """Append-only: a DB trigger (migration 0001) rejects UPDATE and DELETE."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    actor: Mapped[str] = mapped_column(String(128))  # agent:matcher, user:kien, ...
    action: Mapped[str] = mapped_column(String(128))
    entity: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[str | None] = mapped_column(String(64), index=True)
    input_hash: Mapped[str | None] = mapped_column(String(128))
    output: Mapped[dict[str, Any] | None] = mapped_column()
    trace_id: Mapped[str | None] = mapped_column(String(128))  # Langfuse trace
