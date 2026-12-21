"""Mock backends: nothing leaves the machine."""

import uuid
from datetime import datetime


class MockCalendar:
    def busy(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
        return []  # busy times come from the interviews table in mock mode

    def create_event(
        self, summary: str, start: datetime, end: datetime, attendee: str | None
    ) -> str:
        return f"mock-event-{uuid.uuid4().hex[:12]}"

    def cancel_event(self, event_id: str) -> None:
        return None


class MockMail:
    def deliver(self, to: str | None, subject: str, body: str) -> tuple[str, str]:
        return f"mock-msg-{uuid.uuid4().hex[:12]}", "sent"
