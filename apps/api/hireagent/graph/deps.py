"""Everything the graph nodes need from outside, behind small protocols.

Tests use the in-memory versions; the API wires the SQL store (HA-20) and MCP-backed
calendar and outbox (HA-22..26). Keeping side effects here makes each node a plain function.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from langchain_core.language_models import BaseChatModel

from hireagent.guardrails.classifier import Classifier
from hireagent.llm import UsageTracker
from hireagent.schemas.email import EmailDraft, Slot, SlotTakenError
from hireagent.schemas.score import ReviewedExample
from hireagent.services.embeddings import Embedder


class Store(Protocol):
    """Persistence + audit. Every call is one audit_logs row in the SQL version."""

    def save_extraction(self, application_id: str, text: str, method: str) -> None: ...
    def save_injection(self, application_id: str, verdict: dict[str, Any]) -> None: ...
    def save_parsed(self, application_id: str, parsed: dict[str, Any]) -> None: ...
    def save_index(self, application_id: str, text: str, embedder: Embedder | None) -> int: ...
    def save_score(self, application_id: str, match: dict[str, Any]) -> None: ...
    def save_bias_check(self, application_id: str, check: dict[str, Any]) -> None: ...
    def save_example(self, application_id: str, example: ReviewedExample, reviewer: str) -> bool:
        """False when the CV may not serve as an example (flagged by the Guard)."""
        ...

    def similar_examples(
        self, application_id: str, criteria: list[str], limit: int
    ) -> list[ReviewedExample]: ...
    def save_questions(self, application_id: str, questions: list[dict[str, str]]) -> None: ...
    def save_draft(self, application_id: str, draft: EmailDraft) -> str: ...
    def update_draft(self, draft_id: str, subject: str, body: str) -> None: ...
    def create_approval(
        self, application_id: str, action_type: str, payload: dict[str, Any]
    ) -> str: ...
    def record_decision(self, approval_id: str, decision: dict[str, Any]) -> None: ...
    def set_stage(self, application_id: str, stage: str) -> None: ...
    def audit(
        self,
        actor: str,
        action: str,
        entity_id: str,
        output: dict[str, Any],
        entity: str = "application",
        input_hash: str | None = None,
    ) -> None: ...


class Calendar(Protocol):
    def find_slots(self, duration_min: int, count: int) -> list[Slot]: ...


class Outbox(Protocol):
    """Outbound actions. The real one calls MCP tools, which re-check approvals.status.

    Both are safe to repeat after a failure: a draft is sent once, and an application has one
    interview. create_event raises SlotTakenError when someone else has the slot."""

    def send_email(self, draft_id: str, approval_id: str) -> str: ...
    def create_event(self, application_id: str, slot: Slot, approval_id: str) -> str: ...


@dataclass
class Deps:
    store: Store
    calendar: Calendar
    outbox: Outbox
    parse_model: BaseChatModel | None = None
    reason_model: BaseChatModel | None = None
    classifier: Classifier | None = None
    embedder: Embedder | None = None
    use_classifier: bool = True
    use_judge: bool = True
    check_bias: bool = True
    example_count: int = 3
    recheck: bool = True
    tracker: UsageTracker = field(default_factory=UsageTracker)
    interview_minutes: int = 45
    slot_count: int = 3


# In-memory implementations (tests, local demo without a database).


@dataclass
class MemoryStore:
    rows: dict[str, Any] = field(default_factory=dict)
    drafts: dict[str, EmailDraft] = field(default_factory=dict)
    approvals: dict[str, dict[str, Any]] = field(default_factory=dict)
    stages: dict[str, list[str]] = field(default_factory=dict)
    log: list[dict[str, Any]] = field(default_factory=list)
    examples: dict[str, ReviewedExample] = field(default_factory=dict)

    def save_extraction(self, application_id: str, text: str, method: str) -> None:
        self.rows[f"{application_id}:text"] = {"text": text, "method": method}

    def save_injection(self, application_id: str, verdict: dict[str, Any]) -> None:
        self.rows[f"{application_id}:injection"] = verdict

    def save_parsed(self, application_id: str, parsed: dict[str, Any]) -> None:
        self.rows[f"{application_id}:parsed"] = parsed

    def save_index(self, application_id: str, text: str, embedder: Embedder | None) -> int:
        self.rows[f"{application_id}:index"] = text
        return len(embedder([text])) if embedder else 1

    def save_score(self, application_id: str, match: dict[str, Any]) -> None:
        self.rows[f"{application_id}:score"] = match

    def save_bias_check(self, application_id: str, check: dict[str, Any]) -> None:
        self.rows[f"{application_id}:bias"] = check

    def save_example(self, application_id: str, example: ReviewedExample, reviewer: str) -> bool:
        if self.rows.get(f"{application_id}:injection", {}).get("is_attack"):
            return False
        self.examples[application_id] = example
        return True

    def similar_examples(
        self, application_id: str, criteria: list[str], limit: int
    ) -> list[ReviewedExample]:
        return [e for a, e in self.examples.items() if a != application_id][:limit]

    def save_questions(self, application_id: str, questions: list[dict[str, str]]) -> None:
        self.rows[f"{application_id}:questions"] = questions

    def save_draft(self, application_id: str, draft: EmailDraft) -> str:
        draft_id = str(uuid.uuid4())
        self.drafts[draft_id] = draft
        return draft_id

    def update_draft(self, draft_id: str, subject: str, body: str) -> None:
        self.drafts[draft_id] = self.drafts[draft_id].model_copy(
            update={"subject": subject, "body": body}
        )

    def create_approval(
        self, application_id: str, action_type: str, payload: dict[str, Any]
    ) -> str:
        approval_id = str(uuid.uuid4())
        self.approvals[approval_id] = {
            "application_id": application_id,
            "action_type": action_type,
            "payload": payload,
            "status": "pending",
        }
        return approval_id

    def record_decision(self, approval_id: str, decision: dict[str, Any]) -> None:
        self.approvals[approval_id].update(status=decision.get("status"), decision=decision)

    def set_stage(self, application_id: str, stage: str) -> None:
        self.stages.setdefault(application_id, []).append(stage)

    def audit(
        self,
        actor: str,
        action: str,
        entity_id: str,
        output: dict[str, Any],
        entity: str = "application",
        input_hash: str | None = None,
    ) -> None:
        self.log.append(
            {
                "actor": actor,
                "action": action,
                "entity": entity,
                "entity_id": entity_id,
                "input_hash": input_hash,
                "output": output,
            }
        )


@dataclass
class MockCalendar:
    """Weekday slots at 9:00, 10:00, 14:00, 15:00 Vietnam time, starting tomorrow."""

    now: datetime | None = None
    tz: ZoneInfo = field(default_factory=lambda: ZoneInfo("Asia/Ho_Chi_Minh"))

    def find_slots(self, duration_min: int, count: int) -> list[Slot]:
        base = (self.now or datetime.now(self.tz)).astimezone(self.tz)
        day = base.replace(minute=0, second=0, microsecond=0) + timedelta(days=1)
        slots: list[Slot] = []
        while len(slots) < count:
            if day.weekday() < 5:
                for hour in (9, 10, 14, 15):
                    start = day.replace(hour=hour)
                    slots.append(Slot(start=start, end=start + timedelta(minutes=duration_min)))
                    if len(slots) == count:
                        break
            day += timedelta(days=1)
        return slots


@dataclass
class MemoryOutbox:
    """Records what would be sent. Refuses anything without an approval id."""

    sent: list[dict[str, Any]] = field(default_factory=list)
    booked: dict[str, Slot] = field(default_factory=dict)  # by application

    def send_email(self, draft_id: str, approval_id: str) -> str:
        if not approval_id:
            raise PermissionError("send_email needs an approved approval_id")
        self.sent.append({"type": "email", "draft_id": draft_id, "approval_id": approval_id})
        return f"mock-msg-{len(self.sent)}"

    def create_event(self, application_id: str, slot: Slot, approval_id: str) -> str:
        if not approval_id:
            raise PermissionError("create_event needs an approved approval_id")
        if any(
            slot.start < b.end and b.start < slot.end
            for app, b in self.booked.items()
            if app != application_id
        ):
            raise SlotTakenError(slot.start.isoformat())
        self.booked[application_id] = slot
        self.sent.append(
            {"type": "event", "application_id": application_id, "start": slot.start.isoformat()}
        )
        return f"mock-event-{len(self.sent)}"
