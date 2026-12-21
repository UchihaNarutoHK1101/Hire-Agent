"""Google backends. Gmail only creates drafts; a person sends them from Gmail.

Needs GOOGLE_CREDENTIALS_JSON: an authorized-user token file with the scopes below
(created once with Google's OAuth flow, see README). Not used by tests.
"""

import base64
from datetime import datetime
from email.message import EmailMessage
from functools import cache
from typing import Any

from hireagent_mcp.config import settings

SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.freebusy",
    "https://www.googleapis.com/auth/gmail.compose",
]


@cache
def _service(name: str, version: str) -> Any:
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    creds = Credentials.from_authorized_user_file(  # type: ignore[no-untyped-call]
        settings.google_credentials_json, SCOPES
    )
    return build(name, version, credentials=creds, cache_discovery=False)


class GoogleCalendar:
    def busy(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
        body = {
            "timeMin": start.isoformat(),
            "timeMax": end.isoformat(),
            "items": [{"id": settings.google_calendar_id}],
        }
        res = _service("calendar", "v3").freebusy().query(body=body).execute()
        periods = res["calendars"][settings.google_calendar_id]["busy"]
        return [
            (datetime.fromisoformat(p["start"]), datetime.fromisoformat(p["end"])) for p in periods
        ]

    def create_event(
        self, summary: str, start: datetime, end: datetime, attendee: str | None
    ) -> str:
        event: dict[str, Any] = {
            "summary": summary,
            "start": {"dateTime": start.isoformat(), "timeZone": settings.timezone},
            "end": {"dateTime": end.isoformat(), "timeZone": settings.timezone},
        }
        if attendee:
            event["attendees"] = [{"email": attendee}]
        created = (
            _service("calendar", "v3")
            .events()
            .insert(calendarId=settings.google_calendar_id, body=event, sendUpdates="none")
            .execute()
        )
        return str(created["id"])

    def cancel_event(self, event_id: str) -> None:
        _service("calendar", "v3").events().delete(
            calendarId=settings.google_calendar_id, eventId=event_id, sendUpdates="none"
        ).execute()


class GoogleMail:
    def deliver(self, to: str | None, subject: str, body: str) -> tuple[str, str]:
        msg = EmailMessage()
        if to:
            msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        draft = (
            _service("gmail", "v1")
            .users()
            .drafts()
            .create(userId="me", body={"message": {"raw": raw}})
            .execute()
        )
        # Stays "approved": it is a Gmail draft until a person presses Send in Gmail.
        return str(draft["id"]), "approved"
