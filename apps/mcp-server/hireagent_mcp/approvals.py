"""Approval check at the tool layer: the graph is not trusted to have asked a person."""

import uuid
from typing import Any

from sqlalchemy import Connection, select

from hireagent_mcp.db import approvals

APPROVED = ("approved", "edited")


class ApprovalError(PermissionError):
    pass


def require_approval(
    conn: Connection, approval_id: str, application_id: str, action_types: tuple[str, ...]
) -> dict[str, Any]:
    try:
        key = uuid.UUID(approval_id)
    except (ValueError, TypeError) as exc:
        raise ApprovalError(f"invalid approval_id {approval_id!r}") from exc
    row = conn.execute(select(approvals).where(approvals.c.id == key)).mappings().first()
    if row is None:
        raise ApprovalError(f"approval {approval_id} not found")
    if str(row["application_id"]) != str(application_id):
        raise ApprovalError("approval belongs to another application")
    if row["action_type"] not in action_types:
        raise ApprovalError(f"approval is for {row['action_type']}, not {'/'.join(action_types)}")
    if row["status"] not in APPROVED:
        raise ApprovalError(f"approval status is {row['status']}, needs approved")
    return dict(row)
