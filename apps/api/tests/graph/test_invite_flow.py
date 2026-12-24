"""Invitations: failed sends, taken slots, refused drafts and the wait for the candidate."""

from dataclasses import dataclass, field
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from hireagent.graph.build import NO_SLOT_SUITED, SLOT_TAKEN, build_graph
from hireagent.graph.deps import Deps, MemoryOutbox, MemoryStore
from hireagent.schemas.email import Slot

from .test_graph import SchemaFake, make, resume, start

OK = {"status": "approved", "reviewer": "kien"}
NO = {"status": "rejected", "reviewer": "kien"}


@dataclass
class FlakyOutbox(MemoryOutbox):
    """Fails the first call of each kind named in `broken`, the way the MCP client reports it."""

    broken: set[str] = field(default_factory=set)

    def _maybe_fail(self, kind: str) -> None:
        if kind in self.broken:
            self.broken.discard(kind)
            raise ExceptionGroup("unhandled errors in a TaskGroup", [ConnectionError("mail down")])

    def send_email(self, draft_id: str, approval_id: str) -> str:
        self._maybe_fail("email")
        return super().send_email(draft_id, approval_id)

    def create_event(self, application_id: str, slot: Slot, approval_id: str) -> str:
        self._maybe_fail("event")
        return super().create_event(application_id, slot, approval_id)


def invited(broken: set[str] | None = None) -> tuple[Any, Deps, SchemaFake, FlakyOutbox]:
    _, deps, fake = make([5, 4, 4, 4])
    outbox = FlakyOutbox(broken=broken or set())
    deps.outbox = outbox
    return build_graph(deps, InMemorySaver()), deps, fake, outbox


def prompts(fake: SchemaFake) -> list[str]:
    """Record what the Writer is asked from here on."""
    seen: list[str] = []
    original = fake.with_structured_output

    def spy(schema: Any, **kwargs: Any) -> Any:
        runnable = original(schema, **kwargs)
        if schema.__name__ != "EmailText":
            return runnable
        return (lambda messages: seen.append(str(messages[1].content)) or messages) | runnable

    object.__setattr__(fake, "with_structured_output", spy)
    return seen


def pending(deps: Deps) -> list[dict[str, Any]]:
    assert isinstance(deps.store, MemoryStore)
    return [a for a in deps.store.approvals.values() if a["status"] == "pending"]


def test_failed_email_returns_to_the_queue_and_books_nothing() -> None:
    graph, deps, _, outbox = invited({"email"})
    first = start(graph, "cv-ai-01", "a")
    out = resume(graph, "a", {**OK, "status": "edited", "body": "Bản đã sửa"})
    assert outbox.sent == []
    assert out["action_type"] == "send_invite" and out["approval_id"] != first["approval_id"]
    (again,) = pending(deps)
    assert "mail down" in again["payload"]["notice"]
    assert again["payload"]["draft"]["body"] == "Bản đã sửa"  # the edit is not lost
    assert again["payload"]["draft_id"] == first["draft_id"]

    out = resume(graph, "a", OK)
    assert out["action_type"] == "confirm_slot"
    assert [s["type"] for s in outbox.sent] == ["email"]
    assert pending(deps)[0]["payload"]["notice"] is None


def test_failed_booking_keeps_the_answer_step_and_sends_no_second_email() -> None:
    graph, deps, _, outbox = invited({"event"})
    start(graph, "cv-ai-01", "a")
    resume(graph, "a", OK)
    out = resume(graph, "a", {**OK, "slot_index": 2})
    assert (
        out["action_type"] == "confirm_slot"
        and "mail down" in pending(deps)[0]["payload"]["notice"]
    )
    out = resume(graph, "a", {**OK, "slot_index": 2})
    assert out["outcome"] == "scheduled"
    assert [s["type"] for s in outbox.sent] == ["email", "event"]


def test_two_candidates_cannot_get_the_same_slot() -> None:
    graph, deps, fake, outbox = invited()
    for t in ("a", "b"):
        start(graph, "cv-ai-01", t)
        resume(graph, t, OK)
    assert resume(graph, "a", {**OK, "slot_index": 0})["outcome"] == "scheduled"

    seen = prompts(fake)
    old = graph.get_state({"configurable": {"thread_id": "b"}}).values["slots"]
    out = resume(graph, "b", {**OK, "slot_index": 0})
    # Back to the scheduler: a new invitation with other slots, which a person approves again.
    assert out["action_type"] == "send_invite" and "__interrupt__" in out
    assert len(out["slots"]) == 3 and not any(s in old for s in out["slots"])
    assert SLOT_TAKEN in seen[0]
    assert "người khác đặt" in pending(deps)[-1]["payload"]["notice"]
    assert list(outbox.booked) == ["app-a"]

    resume(graph, "b", OK)
    assert resume(graph, "b", {**OK, "slot_index": 0})["outcome"] == "scheduled"
    starts = [s.start for s in outbox.booked.values()]
    assert len(set(starts)) == 2


def test_refused_invite_is_rewritten_with_the_reviewers_note() -> None:
    graph, _, fake, outbox = invited()
    first = start(graph, "cv-ai-01", "a")
    seen = prompts(fake)
    out = resume(graph, "a", {**NO, "choice": "rewrite", "comment": "Ngắn hơn"})
    assert out["action_type"] == "send_invite" and out["draft_id"] != first["draft_id"]
    assert out["slots"] == first["slots"]
    assert "Ngắn hơn" in seen[0] and first["draft"]["body"] in seen[0]
    # The note is used once: the next draft does not carry it.
    resume(graph, "a", {**NO, "choice": "new_slots", "comment": "chuyện nội bộ"})
    assert "Ngắn hơn" not in seen[1] and "chuyện nội bộ" not in seen[1]
    assert outbox.sent == []


def test_refused_invite_can_get_other_slots_or_become_a_rejection() -> None:
    graph, deps, _, outbox = invited()
    first = start(graph, "cv-ai-01", "a")
    out = resume(graph, "a", {**NO, "choice": "new_slots"})
    assert out["action_type"] == "send_invite" and len(out["slots"]) == 3
    assert not any(s in first["slots"] for s in out["slots"])
    out = resume(graph, "a", {**NO, "choice": "reject"})
    assert out["action_type"] == "send_reject" and out["draft"]["kind"] == "reject"
    out = resume(graph, "a", OK)
    assert out["outcome"] == "sent_reject" and "__interrupt__" not in out
    assert [s["type"] for s in outbox.sent] == ["email"]
    assert isinstance(deps.store, MemoryStore) and deps.store.stages["app-a"][-1] == "rejected"


@pytest.mark.parametrize("choice", ["new_slots", "close"])
def test_candidate_who_picks_no_slot(choice: str) -> None:
    graph, deps, fake, outbox = invited()
    start(graph, "cv-ai-01", "a")
    resume(graph, "a", OK)
    seen = prompts(fake)
    out = resume(graph, "a", {**NO, "choice": choice})
    assert outbox.booked == {}
    if choice == "new_slots":
        assert out["action_type"] == "send_invite" and NO_SLOT_SUITED in seen[0]
    else:
        assert out["outcome"] == "closed" and seen == []
        assert isinstance(deps.store, MemoryStore) and deps.store.stages["app-a"][-1] == "rejected"


def test_confirmation_states_the_booked_time_without_the_llm() -> None:
    graph, deps, fake, outbox = invited()
    start(graph, "cv-ai-01", "a")
    resume(graph, "a", OK)
    fake.answers.clear()  # Ollama is off
    out = resume(graph, "a", {**OK, "slot_index": 1})
    booked = outbox.booked["app-a"]
    assert (
        f"{booked.start:%H:%M}–{booked.end:%H:%M} ngày {booked.start:%d/%m/%Y}"
        in (out["draft"]["body"])
    )
    assert "Huy" in out["draft"]["body"] and out["draft"]["to"] == "huy.lequang@example.com"

    outbox.broken = {"email"}
    out = resume(graph, "a", OK)
    assert out["action_type"] == "send_confirmation"
    assert "mail down" in pending(deps)[0]["payload"]["notice"]
    assert resume(graph, "a", OK)["outcome"] == "sent_confirmation"


def test_confirmation_can_be_skipped_and_the_interview_stays() -> None:
    graph, deps, _, outbox = invited()
    start(graph, "cv-ai-01", "a")
    resume(graph, "a", OK)
    resume(graph, "a", {**OK, "slot_index": 0})
    out = resume(graph, "a", {**NO, "choice": "skip"})
    assert "__interrupt__" not in out and "app-a" in outbox.booked
    assert [s["type"] for s in outbox.sent] == ["email", "event"]
    assert isinstance(deps.store, MemoryStore) and deps.store.stages["app-a"][-1] == "scheduled"
