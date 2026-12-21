"""Append-only audit log writer (HA-20).

Every node and every human decision writes one row. The table has a trigger that rejects
UPDATE and DELETE (migration 0001), so this module only ever inserts.
"""

import hashlib
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from hireagent.db.models import AuditLog


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_audit(
    session: Session,
    *,
    actor: str,
    action: str,
    entity: str,
    entity_id: str | None,
    output: dict[str, Any] | None = None,
    input_hash: str | None = None,
    trace_id: str | None = None,
) -> AuditLog:
    row = AuditLog(
        actor=actor,
        action=action,
        entity=entity,
        entity_id=entity_id,
        output=output,
        input_hash=input_hash,
        trace_id=trace_id,
    )
    session.add(row)
    return row
