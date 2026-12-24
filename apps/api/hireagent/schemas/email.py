"""Writer and Scheduler outputs."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class Slot(BaseModel):
    start: datetime
    end: datetime


class SlotTakenError(RuntimeError):
    """The slot was free when it was offered, and is not any more."""


class EmailDraft(BaseModel):
    kind: Literal["invite", "reject", "follow_up"]
    to: str | None
    subject: str
    body: str


class EmailText(BaseModel):
    """What the Writer LLM returns."""

    subject: str = Field(description="Short subject line")
    body: str = Field(description="Plain-text email body, signed by the recruiting team")
