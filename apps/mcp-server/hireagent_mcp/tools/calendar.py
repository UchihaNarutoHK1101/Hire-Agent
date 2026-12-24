"""Calendar tools: free slots, create event (approved only), cancel (HA-24)."""

import uuid
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from mcp.server.fastmcp import FastMCP
from sqlalchemy import Connection, func, insert, select, update

from hireagent_mcp.approvals import ApprovalError, require_approval
from hireagent_mcp.audit import audit
from hireagent_mcp.db import applications, candidates, interviews, jobs
from hireagent_mcp.tools import ToolContext

# One booking at a time: two bookings checking the same free slot at once would both take it.
_BOOKING_LOCK = 0x4A1E_B00C


def _overlaps(a0: datetime, a1: datetime, busy: list[tuple[datetime, datetime]]) -> bool:
    return any(a0 < b1 and b0 < a1 for b0, b1 in busy)


def find_slots(
    conn: Connection,
    ctx: ToolContext,
    duration_min: int = 45,
    count: int = 3,
    days_ahead: int = 10,
    now: datetime | None = None,
) -> list[dict[str, str]]:
    tz = ZoneInfo(ctx.timezone)
    now = (now or datetime.now(tz)).astimezone(tz)
    horizon = now + timedelta(days=days_ahead)
    booked = [
        (r.start_at, r.end_at)
        for r in conn.execute(
            select(interviews.c.start_at, interviews.c.end_at).where(
                interviews.c.status != "cancelled",
                interviews.c.end_at > now,
                interviews.c.start_at < horizon,
            )
        )
    ]
    busy = booked + ctx.calendar.busy(now, horizon)
    slots: list[dict[str, str]] = []
    day = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    while day < horizon and len(slots) < count:
        if day.weekday() < 5:
            for hour in ctx.slot_hours:
                start = day.replace(hour=hour)
                end = start + timedelta(minutes=duration_min)
                if not _overlaps(start, end, busy):
                    slots.append({"start": start.isoformat(), "end": end.isoformat()})
                if len(slots) == count:
                    break
        day += timedelta(days=1)
    return slots


def create_event(
    conn: Connection,
    ctx: ToolContext,
    application_id: str,
    start: str,
    end: str,
    approval_id: str,
) -> dict[str, Any]:
    """Book the slot the candidate picked: `{"status": "booked", ...}`, or
    `{"status": "slot_taken"}` when someone else has it by now.

    Safe to call again: the same slot for the same application returns the booking it already
    has, and another slot replaces it, so an application never holds two interviews.
    """
    approval = require_approval(conn, approval_id, application_id, ("confirm_slot",))
    start_at, end_at = datetime.fromisoformat(start), datetime.fromisoformat(end)
    offered = (approval.get("payload") or {}).get("slots") or []
    if (start_at, end_at) not in [
        (datetime.fromisoformat(s["start"]), datetime.fromisoformat(s["end"])) for s in offered
    ]:
        raise ApprovalError("slot is not one of those offered to the candidate")

    conn.execute(select(func.pg_advisory_xact_lock(_BOOKING_LOCK)))
    app_id = uuid.UUID(application_id)
    active = (
        conn.execute(
            select(interviews).where(
                interviews.c.status != "cancelled",
                (interviews.c.application_id == app_id)
                | ((interviews.c.start_at < end_at) & (interviews.c.end_at > start_at)),
            )
        )
        .mappings()
        .all()
    )
    own = [r for r in active if r["application_id"] == app_id]
    for r in own:
        if (r["start_at"], r["end_at"]) == (start_at, end_at):
            return {
                "status": "booked",
                "interview_id": str(r["id"]),
                "event_id": r["calendar_event_id"],
            }
    if len(own) < len(active) or _overlaps(start_at, end_at, ctx.calendar.busy(start_at, end_at)):
        audit(
            conn,
            "create_event_slot_taken",
            "application",
            application_id,
            {"start": start, "end": end, "approval_id": approval_id},
        )
        return {"status": "slot_taken"}

    info = (
        conn.execute(
            select(jobs.c.title, candidates.c.email)
            .select_from(applications)
            .join(jobs, jobs.c.id == applications.c.job_id)
            .join(candidates, candidates.c.id == applications.c.candidate_id)
            .where(applications.c.id == app_id)
        )
        .mappings()
        .one()
    )
    event_id = ctx.calendar.create_event(
        f"Phỏng vấn: {info['title']}", start_at, end_at, info["email"]
    )
    interview_id = uuid.uuid4()
    conn.execute(
        insert(interviews).values(
            id=interview_id,
            application_id=app_id,
            start_at=start_at,
            end_at=end_at,
            calendar_event_id=event_id,
            status="confirmed",
        )
    )
    audit(
        conn,
        "create_event",
        "interview",
        str(interview_id),
        {"application_id": application_id, "event_id": event_id, "approval_id": approval_id},
    )
    for r in own:
        cancel_event(conn, ctx, str(r["id"]))
    return {"status": "booked", "interview_id": str(interview_id), "event_id": event_id}


def cancel_event(conn: Connection, ctx: ToolContext, interview_id: str) -> dict[str, Any]:
    row = (
        conn.execute(select(interviews).where(interviews.c.id == uuid.UUID(interview_id)))
        .mappings()
        .first()
    )
    if row is None:
        raise ValueError(f"interview {interview_id} not found")
    if row["calendar_event_id"]:
        ctx.calendar.cancel_event(row["calendar_event_id"])
    conn.execute(update(interviews).where(interviews.c.id == row["id"]).values(status="cancelled"))
    audit(conn, "cancel_event", "interview", interview_id, {})
    return {"interview_id": interview_id, "status": "cancelled"}


def register(mcp: FastMCP, ctx: ToolContext) -> None:
    @mcp.tool(name="find_slots")
    def _find(duration_min: int = 45, count: int = 3, days_ahead: int = 10) -> list[dict[str, str]]:
        """Free interview slots on weekdays, skipping booked interviews and busy times."""
        with ctx.engine.connect() as conn:
            return find_slots(conn, ctx, duration_min, count, days_ahead)

    @mcp.tool(name="create_event")
    def _create(application_id: str, start: str, end: str, approval_id: str) -> dict[str, Any]:
        """Book the slot a candidate picked. Refused unless approval_id is an approved
        confirm_slot for this application that lists the slot. Returns status booked, or
        slot_taken when the time is no longer free."""
        try:
            with ctx.engine.begin() as conn:
                return create_event(conn, ctx, application_id, start, end, approval_id)
        except ApprovalError as exc:
            with ctx.engine.begin() as conn:
                audit(
                    conn,
                    "create_event_refused",
                    "application",
                    application_id,
                    {"reason": str(exc)},
                )
            raise

    @mcp.tool(name="cancel_event")
    def _cancel(interview_id: str) -> dict[str, Any]:
        """Cancel a booked interview."""
        with ctx.engine.begin() as conn:
            return cancel_event(conn, ctx, interview_id)
