"""Every tool call writes one audit_logs row (append-only table)."""

from typing import Any

from sqlalchemy import Connection, insert

from hireagent_mcp.db import audit_logs


def audit(
    conn: Connection, tool: str, entity: str, entity_id: str | None, output: dict[str, Any]
) -> None:
    conn.execute(
        insert(audit_logs).values(
            actor="mcp:hireagent", action=tool, entity=entity, entity_id=entity_id, output=output
        )
    )
