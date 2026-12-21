"""ATS tools: list/update candidates and applications (HA-23)."""

import uuid
from typing import Any

from mcp.server.fastmcp import FastMCP
from sqlalchemy import Connection, select, update

from hireagent_mcp.audit import audit
from hireagent_mcp.db import applications, candidates, jobs, scores
from hireagent_mcp.tools import ToolContext

STAGES = ("new", "parsed", "scored", "shortlisted", "scheduled", "rejected", "hired")
# Stages a tool may set directly. scheduled/rejected only follow an approved action.
MANUAL_STAGES = ("new", "parsed", "scored", "shortlisted", "hired")


def list_applications(
    conn: Connection, job_id: str | None = None, stage: str | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    q = (
        select(
            applications.c.id,
            applications.c.stage,
            jobs.c.title.label("job_title"),
            candidates.c.full_name,
        )
        .join(jobs, jobs.c.id == applications.c.job_id)
        .join(candidates, candidates.c.id == applications.c.candidate_id)
        .limit(min(max(limit, 1), 200))
    )
    if job_id:
        q = q.where(applications.c.job_id == uuid.UUID(job_id))
    if stage:
        q = q.where(applications.c.stage == stage)
    return [
        {**dict(r), "id": str(r["id"])}
        for r in conn.execute(q.order_by(applications.c.id)).mappings()
    ]


def get_candidate(conn: Connection, application_id: str) -> dict[str, Any]:
    app_id = uuid.UUID(application_id)
    row = (
        conn.execute(
            select(
                applications.c.id,
                applications.c.stage,
                candidates.c.full_name,
                candidates.c.email,
                candidates.c.parsed,
                candidates.c.injection_flag,
            )
            .join(candidates, candidates.c.id == applications.c.candidate_id)
            .where(applications.c.id == app_id)
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ValueError(f"application {application_id} not found")
    latest = (
        conn.execute(
            select(scores.c.total, scores.c.per_criterion)
            .where(scores.c.application_id == app_id)
            .order_by(scores.c.created_at.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    return {**dict(row), "id": str(row["id"]), "score": dict(latest) if latest else None}


def update_stage(conn: Connection, application_id: str, stage: str) -> dict[str, Any]:
    if stage not in MANUAL_STAGES:
        raise ValueError(f"stage must be one of {MANUAL_STAGES}; {stage} follows an approval")
    n = conn.execute(
        update(applications)
        .where(applications.c.id == uuid.UUID(application_id))
        .values(stage=stage)
    ).rowcount
    if n == 0:
        raise ValueError(f"application {application_id} not found")
    audit(conn, "update_stage", "application", application_id, {"stage": stage})
    return {"id": application_id, "stage": stage}


def add_note(conn: Connection, application_id: str, note: str, author: str) -> dict[str, Any]:
    audit(conn, "add_note", "application", application_id, {"note": note[:2000], "author": author})
    return {"id": application_id, "noted": True}


def register(mcp: FastMCP, ctx: ToolContext) -> None:
    @mcp.tool(name="list_applications")
    def _list(
        job_id: str | None = None, stage: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        """List applications, optionally for one job and/or one stage."""
        with ctx.engine.connect() as conn:
            return list_applications(conn, job_id, stage, limit)

    @mcp.tool(name="get_candidate")
    def _get(application_id: str) -> dict[str, Any]:
        """Candidate details and latest score for an application."""
        with ctx.engine.connect() as conn:
            return get_candidate(conn, application_id)

    @mcp.tool(name="update_stage")
    def _stage(application_id: str, stage: str) -> dict[str, Any]:
        """Move an application to a stage (not scheduled/rejected, which need an approval)."""
        with ctx.engine.begin() as conn:
            return update_stage(conn, application_id, stage)

    @mcp.tool(name="add_note")
    def _note(application_id: str, note: str, author: str = "agent") -> dict[str, Any]:
        """Attach a note to an application (stored in the audit log)."""
        with ctx.engine.begin() as conn:
            return add_note(conn, application_id, note, author)
