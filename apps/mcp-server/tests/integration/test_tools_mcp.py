"""HA-26: call the tools through a real MCP client over streamable HTTP, against Postgres.

The server runs in a thread with uvicorn; the schema comes from the API's Alembic
migrations. Skips when Postgres is not reachable.
"""

import json
import socket
import threading
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import create_engine, insert, select, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from hireagent_mcp.backends.mock import MockCalendar, MockMail
from hireagent_mcp.config import Settings
from hireagent_mcp.db import (
    applications,
    approvals,
    audit_logs,
    candidates,
    email_drafts,
    interviews,
)
from hireagent_mcp.server import create_server
from hireagent_mcp.tools import ToolContext

API_DIR = Path(__file__).resolve().parents[3] / "api"
TOKEN = "test-token"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def db() -> Iterator[Engine]:
    url = Settings().database_url
    eng = create_engine(url)
    try:
        with eng.connect() as c:
            c.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("Postgres not reachable")
    pytest.importorskip("alembic", reason="needs the API package for migrations")
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "hireagent" / "db" / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    yield eng


@pytest.fixture(scope="module")
def server_url(db: Engine) -> Iterator[str]:
    port = _free_port()
    cfg = Settings(mcp_auth_token=TOKEN, mcp_public_url=f"http://127.0.0.1:{port}")
    ctx = ToolContext(engine=db, calendar=MockCalendar(), mail=MockMail())
    app = create_server(cfg, ctx).streamable_http_app()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture
def app_row(db: Engine) -> dict[str, str]:
    return new_application(db)


def new_application(db: Engine) -> dict[str, str]:
    job_id, cand_id, app_id, draft_id = (uuid.uuid4() for _ in range(4))
    with db.begin() as c:
        c.execute(
            text("INSERT INTO jobs (id, title, jd_text) VALUES (:id, :t, 'jd')"),
            {"id": job_id, "t": "Backend Developer Junior"},
        )
        c.execute(
            insert(candidates).values(id=cand_id, full_name="Test User", email="t@example.com")
        )
        c.execute(
            insert(applications).values(
                id=app_id, job_id=job_id, candidate_id=cand_id, stage="shortlisted"
            )
        )
        c.execute(
            insert(email_drafts).values(
                id=draft_id,
                application_id=app_id,
                kind="invite",
                subject="Hi",
                body="Body",
                status="draft",
            )
        )
    return {"app": str(app_id), "draft": str(draft_id)}


def call(url: str, tool: str, args: dict[str, Any], token: str | None = TOKEN) -> Any:
    async def run() -> Any:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        async with (
            httpx.AsyncClient(headers=headers) as http,
            streamable_http_client(f"{url}/mcp", http_client=http) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            if tool == "__list__":
                return [t.name for t in (await session.list_tools()).tools]
            result = await session.call_tool(tool, args)
        if result.isError:
            return {"error": " ".join(getattr(c, "text", "") for c in result.content)}
        if result.structuredContent is not None:
            return result.structuredContent.get("result", result.structuredContent)
        return json.loads(result.content[0].text)  # type: ignore[union-attr]

    return anyio.run(run)


def approve(
    db: Engine,
    app_id: str,
    draft_id: str,
    action: str = "send_invite",
    status: str = "approved",
    slots: list[dict[str, str]] | None = None,
) -> str:
    approval_id = uuid.uuid4()
    with db.begin() as c:
        c.execute(
            insert(approvals).values(
                id=approval_id,
                application_id=uuid.UUID(app_id),
                action_type=action,
                payload={"draft_id": draft_id, "slots": slots},
                status=status,
            )
        )
        if status == "approved":
            c.execute(
                update(email_drafts)
                .where(email_drafts.c.id == uuid.UUID(draft_id))
                .values(status="approved")
            )
    return str(approval_id)


def test_requires_token(server_url: str) -> None:
    r = httpx.post(f"{server_url}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert r.status_code == 401
    r = httpx.post(
        f"{server_url}/mcp",
        headers={"Authorization": "Bearer wrong"},
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
    )
    assert r.status_code == 401


def test_lists_all_tools(server_url: str) -> None:
    assert set(call(server_url, "__list__", {})) == {
        "list_applications",
        "get_candidate",
        "update_stage",
        "add_note",
        "find_slots",
        "create_event",
        "cancel_event",
        "create_draft",
        "send_draft",
    }


def test_ats_tools(server_url: str, app_row: dict[str, str]) -> None:
    cand = call(server_url, "get_candidate", {"application_id": app_row["app"]})
    assert cand["full_name"] == "Test User" and cand["stage"] == "shortlisted"
    listed = call(server_url, "list_applications", {"stage": "shortlisted", "limit": 200})
    assert app_row["app"] in {a["id"] for a in listed}
    out = call(server_url, "update_stage", {"application_id": app_row["app"], "stage": "scheduled"})
    assert "error" in out and "approval" in out["error"]
    assert call(server_url, "add_note", {"application_id": app_row["app"], "note": "ok"})["noted"]


def test_send_draft_refused_without_approval(
    server_url: str, db: Engine, app_row: dict[str, str]
) -> None:
    pending = approve(db, app_row["app"], app_row["draft"], status="pending")
    out = call(server_url, "send_draft", {"draft_id": app_row["draft"], "approval_id": pending})
    assert "error" in out and "pending" in out["error"]
    out = call(server_url, "send_draft", {"draft_id": app_row["draft"], "approval_id": "approved"})
    assert "error" in out
    with db.connect() as c:
        refused = (
            c.execute(select(audit_logs.c.action).where(audit_logs.c.entity_id == app_row["draft"]))
            .scalars()
            .all()
        )
        status = c.execute(
            select(email_drafts.c.status).where(email_drafts.c.id == uuid.UUID(app_row["draft"]))
        ).scalar()
    assert refused.count("send_draft_refused") == 2
    assert status == "draft"


def test_send_draft_after_approval(server_url: str, db: Engine, app_row: dict[str, str]) -> None:
    approval_id = approve(db, app_row["app"], app_row["draft"])
    out = call(server_url, "send_draft", {"draft_id": app_row["draft"], "approval_id": approval_id})
    assert out["status"] == "sent" and out["external_id"].startswith("mock-msg-")
    # Asking again, with the same approval or a later one for the same draft, sends nothing new.
    again = {"draft_id": app_row["draft"], "approval_id": approval_id}
    assert call(server_url, "send_draft", again) == out
    again["approval_id"] = approve(db, app_row["app"], app_row["draft"])
    assert call(server_url, "send_draft", again) == out


def test_confirmation_can_be_sent(server_url: str, db: Engine, app_row: dict[str, str]) -> None:
    approval_id = approve(db, app_row["app"], app_row["draft"], "send_confirmation")
    out = call(server_url, "send_draft", {"draft_id": app_row["draft"], "approval_id": approval_id})
    assert out["status"] == "sent"


def test_approval_for_other_application_is_refused(
    server_url: str, db: Engine, app_row: dict[str, str]
) -> None:
    other = approve(db, app_row["app"], app_row["draft"])
    slots = call(server_url, "find_slots", {"count": 1})
    fake_app = str(uuid.uuid4())
    out = call(
        server_url,
        "create_event",
        {"application_id": fake_app, **slots[0], "approval_id": other},
    )
    assert "error" in out and "another application" in out["error"]


def book(url: str, db: Engine, row: dict[str, str], slot: dict[str, str]) -> Any:
    approval_id = approve(db, row["app"], row["draft"], "confirm_slot", slots=[slot])
    return call(
        url, "create_event", {"application_id": row["app"], **slot, "approval_id": approval_id}
    )


def interviews_of(db: Engine, app_id: str) -> list[str]:
    q = select(interviews.c.status).where(interviews.c.application_id == uuid.UUID(app_id))
    with db.connect() as c:
        return sorted(c.execute(q).scalars())


def test_calendar_books_and_slot_disappears(
    server_url: str, db: Engine, app_row: dict[str, str]
) -> None:
    slots = call(server_url, "find_slots", {"count": 3})
    assert len(slots) == 3
    booked = book(server_url, db, app_row, slots[0])
    assert booked["status"] == "booked" and booked["event_id"].startswith("mock-event-")
    after = call(server_url, "find_slots", {"count": 3})
    assert slots[0] not in after
    cancelled = call(server_url, "cancel_event", {"interview_id": booked["interview_id"]})
    assert cancelled["status"] == "cancelled"


def test_booking_needs_the_candidates_choice(
    server_url: str, db: Engine, app_row: dict[str, str]
) -> None:
    slots = call(server_url, "find_slots", {"count": 2})
    args = {"application_id": app_row["app"], **slots[0]}
    invite = approve(db, app_row["app"], app_row["draft"], slots=slots)
    out = call(server_url, "create_event", {**args, "approval_id": invite})
    assert "confirm_slot" in out["error"]  # approving the email books nothing
    other = approve(db, app_row["app"], app_row["draft"], "confirm_slot", slots=slots[1:])
    out = call(server_url, "create_event", {**args, "approval_id": other})
    assert "not one of those offered" in out["error"]
    assert interviews_of(db, app_row["app"]) == []


def test_repeated_booking_keeps_one_interview_and_another_slot_moves_it(
    server_url: str, db: Engine, app_row: dict[str, str]
) -> None:
    slots = call(server_url, "find_slots", {"count": 2})
    first = book(server_url, db, app_row, slots[0])
    assert book(server_url, db, app_row, slots[0]) == first
    assert interviews_of(db, app_row["app"]) == ["confirmed"]
    moved = book(server_url, db, app_row, slots[1])
    assert moved["interview_id"] != first["interview_id"]
    assert interviews_of(db, app_row["app"]) == ["cancelled", "confirmed"]
    assert call(server_url, "find_slots", {"count": 1}) == slots[:1]  # the old time is free
    call(server_url, "cancel_event", {"interview_id": moved["interview_id"]})


def test_simultaneous_bookings_of_one_slot(server_url: str, db: Engine) -> None:
    """Six candidates confirmed for the same time at the same moment: one gets it."""
    slot = call(server_url, "find_slots", {"count": 1})[0]
    rows = [new_application(db) for _ in range(6)]
    with ThreadPoolExecutor(6) as pool:
        out = list(pool.map(lambda r: book(server_url, db, r, slot), rows))
    assert sorted(o["status"] for o in out) == ["booked"] + ["slot_taken"] * 5
    booked = next(o for o in out if o["status"] == "booked")
    call(server_url, "cancel_event", {"interview_id": booked["interview_id"]})
