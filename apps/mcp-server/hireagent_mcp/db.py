"""SQLAlchemy Core view of the tables the tools touch.

The API owns the schema (Alembic in apps/api); this package only declares the columns it
reads or writes, so it does not depend on the API package.
"""

from functools import cache

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Engine,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    Uuid,
    create_engine,
)
from sqlalchemy.dialects.postgresql import ENUM, JSONB

from hireagent_mcp.config import settings

metadata = MetaData()
_JSON = JSON().with_variant(JSONB(), "postgresql")


def _enum(name: str, *values: str) -> ENUM:
    # Types are created by the API's Alembic migration.
    return ENUM(*values, name=name, create_type=False)


STAGE = _enum(
    "application_stage", "new", "parsed", "scored", "shortlisted", "scheduled", "rejected", "hired"
)
INTERVIEW_STATUS = _enum("interview_status", "proposed", "confirmed", "cancelled")
EMAIL_KIND = _enum("email_kind", "invite", "reject", "follow_up")
EMAIL_STATUS = _enum("email_status", "draft", "approved", "sent", "discarded")
APPROVAL_STATUS = _enum("approval_status", "pending", "approved", "rejected", "edited")

jobs = Table("jobs", metadata, Column("id", Uuid, primary_key=True), Column("title", String))
candidates = Table(
    "candidates",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("full_name", String),
    Column("email", String),
    Column("phone", String),
    Column("parsed", _JSON),
    Column("injection_flag", Boolean),
)
applications = Table(
    "applications",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("job_id", Uuid),
    Column("candidate_id", Uuid),
    Column("stage", STAGE),
    Column("thread_id", String),
)
scores = Table(
    "scores",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("application_id", Uuid),
    Column("total", Float),
    Column("per_criterion", _JSON),
    Column("created_at", DateTime(timezone=True)),
)
interviews = Table(
    "interviews",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("application_id", Uuid),
    Column("start_at", DateTime(timezone=True)),
    Column("end_at", DateTime(timezone=True)),
    Column("calendar_event_id", String),
    Column("status", INTERVIEW_STATUS),
)
email_drafts = Table(
    "email_drafts",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("application_id", Uuid),
    Column("kind", EMAIL_KIND),
    Column("subject", String),
    Column("body", Text),
    Column("status", EMAIL_STATUS),
)
approvals = Table(
    "approvals",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("application_id", Uuid),
    Column("action_type", String),
    Column("payload", _JSON),
    Column("status", APPROVAL_STATUS),
)
audit_logs = Table(
    "audit_logs",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("actor", String),
    Column("action", String),
    Column("entity", String),
    Column("entity_id", String),
    Column("input_hash", String),
    Column("output", _JSON),
    Column("trace_id", String),
)


@cache
def engine() -> Engine:
    return create_engine(settings.database_url, pool_pre_ping=True)
