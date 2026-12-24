"""Gmail tools: create draft; send only an approved draft (HA-25).

`send_draft` checks two things in the database itself: the approval is approved for this
application, and the draft's own status is approved. With the google backend it only
creates a Gmail draft; a person presses Send in Gmail. A draft goes out once: sending it
again returns the first result.
"""

import uuid
from typing import Any

from mcp.server.fastmcp import FastMCP
from sqlalchemy import Connection, insert, select, update

from hireagent_mcp.approvals import ApprovalError, require_approval
from hireagent_mcp.audit import audit
from hireagent_mcp.db import applications, audit_logs, candidates, email_drafts
from hireagent_mcp.tools import ToolContext

KINDS = ("invite", "reject", "follow_up")


def create_draft(
    conn: Connection, application_id: str, kind: str, subject: str, body: str
) -> dict[str, Any]:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    draft_id = uuid.uuid4()
    conn.execute(
        insert(email_drafts).values(
            id=draft_id,
            application_id=uuid.UUID(application_id),
            kind=kind,
            subject=subject,
            body=body,
            status="draft",
        )
    )
    audit(conn, "create_draft", "email_draft", str(draft_id), {"kind": kind})
    return {"draft_id": str(draft_id), "status": "draft"}


def send_draft(
    conn: Connection, ctx: ToolContext, draft_id: str, approval_id: str
) -> dict[str, Any]:
    draft = (
        conn.execute(
            select(email_drafts).where(email_drafts.c.id == uuid.UUID(draft_id)).with_for_update()
        )
        .mappings()
        .first()
    )
    if draft is None:
        raise ValueError(f"draft {draft_id} not found")
    application_id = str(draft["application_id"])
    approval = require_approval(
        conn, approval_id, application_id, ("send_invite", "send_reject", "send_confirmation")
    )
    if (approval.get("payload") or {}).get("draft_id") != draft_id:
        raise ApprovalError("approval was given for a different draft")
    # The caller may have lost the answer to a send that worked, and ask again. The status
    # alone cannot tell: with Google it stays "approved" after the Gmail draft is made.
    sent = conn.execute(
        select(audit_logs.c.output)
        .where(audit_logs.c.action == "send_draft", audit_logs.c.entity_id == draft_id)
        .limit(1)
    ).scalar()
    if sent:
        conn.execute(
            update(email_drafts)
            .where(email_drafts.c.id == draft["id"])
            .values(status=sent["status"])
        )
        return {
            "draft_id": draft_id,
            "external_id": sent["external_id"],
            "status": sent["status"],
        }
    if draft["status"] != "approved":
        raise ApprovalError(f"draft status is {draft['status']}, needs approved")
    to = conn.execute(
        select(candidates.c.email)
        .select_from(applications)
        .join(candidates, candidates.c.id == applications.c.candidate_id)
        .where(applications.c.id == draft["application_id"])
    ).scalar()
    external_id, status = ctx.mail.deliver(to, draft["subject"], draft["body"])
    conn.execute(update(email_drafts).where(email_drafts.c.id == draft["id"]).values(status=status))
    audit(
        conn,
        "send_draft",
        "email_draft",
        draft_id,
        {"external_id": external_id, "status": status, "approval_id": approval_id},
    )
    return {"draft_id": draft_id, "external_id": external_id, "status": status}


def register(mcp: FastMCP, ctx: ToolContext) -> None:
    @mcp.tool(name="create_draft")
    def _create(application_id: str, kind: str, subject: str, body: str) -> dict[str, Any]:
        """Save an email draft (invite, reject or follow_up). Nothing is sent."""
        with ctx.engine.begin() as conn:
            return create_draft(conn, application_id, kind, subject, body)

    @mcp.tool(name="send_draft")
    def _send(draft_id: str, approval_id: str) -> dict[str, Any]:
        """Send an approved draft. Refused unless a person approved this exact draft."""
        try:
            with ctx.engine.begin() as conn:
                return send_draft(conn, ctx, draft_id, approval_id)
        except ApprovalError as exc:
            # Separate transaction: the refused attempt must stay in the audit log.
            with ctx.engine.begin() as conn:
                audit(conn, "send_draft_refused", "email_draft", draft_id, {"reason": str(exc)})
            raise
