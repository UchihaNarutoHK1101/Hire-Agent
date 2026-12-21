"""Backends selected via MCP_BACKEND: mock (default) or google.

Mock keeps everything in Postgres; google calls Calendar and Gmail (drafts only) with the
OAuth token in GOOGLE_CREDENTIALS_JSON.
"""

from datetime import datetime
from typing import Protocol


class CalendarBackend(Protocol):
    def busy(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]: ...
    def create_event(
        self, summary: str, start: datetime, end: datetime, attendee: str | None
    ) -> str: ...
    def cancel_event(self, event_id: str) -> None: ...


class MailBackend(Protocol):
    def deliver(self, to: str | None, subject: str, body: str) -> tuple[str, str]:
        """Returns (external_id, resulting email status)."""
        ...
