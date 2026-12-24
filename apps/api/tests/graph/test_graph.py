"""HA-17/18/19: full graph runs with fake models, in-memory store, mock calendar and outbox."""

from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from hireagent.graph.build import build_graph
from hireagent.graph.deps import Deps, MemoryOutbox, MemoryStore, MockCalendar
from hireagent.schemas import (
    Criterion,
    EmailText,
    InterviewQuestions,
    MatchDraft,
    ParsedCV,
    Rubric,
)

DATA = Path(__file__).resolve().parents[4] / "data" / "cvs" / "pdf"
RUBRIC = Rubric(
    criteria=[
        Criterion(name="Python", description="Python", weight=3, must_have=True),
        Criterion(name="ML", description="scikit-learn", weight=2, must_have=False),
        Criterion(name="Git", description="Git", weight=1, must_have=False),
        Criterion(name="LLM", description="OpenAI API", weight=2, must_have=False),
    ]
)


class SchemaFake(BaseChatModel):
    """Answers structured calls by schema name; counts calls."""

    answers: dict[str, Any]
    calls: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "fake"

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(""))])

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        def respond(messages: list[BaseMessage]) -> dict[str, Any]:
            self.calls.append(schema.__name__)
            return {
                "raw": AIMessage("{}"),
                "parsed": self.answers[schema.__name__],
                "parsing_error": None,
            }

        return RunnableLambda(respond)


def match_draft(scores: list[int]) -> MatchDraft:
    quotes = [
        "Third-year IT student with a solid Python base",
        "Trained gradient boosting on 20k listings",
        "Comfortable with Git; limited Linux experience",
        "Has used the OpenAI API in a hackathon",
    ]
    return MatchDraft(
        scores=[
            MatchDraft.Item(criterion=c.name, score=s, evidence=[q] if s else [], reasoning="r")
            for c, s, q in zip(RUBRIC.criteria, scores, quotes, strict=True)
        ]
    )


def make(scores: list[int]) -> tuple[Any, Deps, SchemaFake]:
    parsed = ParsedCV.empty().model_copy(
        update={"full_name": "Le Quang Huy", "email": "huy.lequang@example.com"}
    )
    questions = [
        InterviewQuestions.Item(criterion=c.name, question=f"Kể về {c.name}?")
        for c in RUBRIC.criteria
    ]
    fake = SchemaFake(
        answers={
            "InterviewQuestions": InterviewQuestions(questions=questions),
            "ParsedCV": parsed,
            "MatchDraft": match_draft(scores),
            "EmailText": EmailText(subject="HireAgent", body="Xin chào Huy"),
        },
        calls=[],
    )
    deps = Deps(
        store=MemoryStore(),
        calendar=MockCalendar(now=datetime(2026, 12, 21, 8, tzinfo=ZoneInfo("Asia/Ho_Chi_Minh"))),
        outbox=MemoryOutbox(),
        parse_model=fake,
        reason_model=fake,
        use_classifier=False,
    )
    return build_graph(deps, InMemorySaver()), deps, fake


def start(graph: Any, cv: str, thread: str) -> dict[str, Any]:
    config = {"configurable": {"thread_id": thread}}
    state = {
        "application_id": f"app-{thread}",
        "cv_path": str(DATA / f"{cv}.pdf"),
        "job_title": "AI Engineer Intern",
        "rubric": RUBRIC.model_dump(),
        "language": "vi",
    }
    return dict(graph.invoke(state, config))


def resume(graph: Any, thread: str, decision: dict[str, Any]) -> dict[str, Any]:
    return dict(graph.invoke(Command(resume=decision), {"configurable": {"thread_id": thread}}))


def test_shortlist_invites_then_waits_for_the_candidate_to_pick() -> None:
    graph, deps, fake = make([5, 4, 4, 4])
    out = start(graph, "cv-ai-01", "t1")
    assert "__interrupt__" in out
    assert out["route"] == "shortlist" and out["action_type"] == "send_invite"
    assert len(out["slots"]) == 3
    assert fake.calls == ["ParsedCV", "MatchDraft", "InterviewQuestions", "EmailText"]
    outbox = deps.outbox
    assert isinstance(outbox, MemoryOutbox) and outbox.sent == []  # nothing before approval

    out = resume(graph, "t1", {"status": "approved", "reviewer": "kien"})
    # The email offers three slots, so nothing is booked until the candidate has answered.
    assert "__interrupt__" in out
    assert out["outcome"] == "sent_invite" and out["action_type"] == "confirm_slot"
    assert [s["type"] for s in outbox.sent] == ["email"]
    store = deps.store
    assert isinstance(store, MemoryStore)
    assert store.stages["app-t1"] == ["parsed", "scored", "shortlisted"]

    picked = out["slots"][1]["start"]
    out = resume(graph, "t1", {"status": "approved", "reviewer": "kien", "slot_index": 1})
    assert out["outcome"] == "scheduled" and out["action_type"] == "send_confirmation"
    assert [s["type"] for s in outbox.sent] == ["email", "event"]
    assert [s["start"] for s in out["slots"]] == [outbox.sent[1]["start"]] == [picked]
    assert store.stages["app-t1"][-1] == "scheduled"

    # The confirmation is one more email, so it waits for a person as well.
    out = resume(graph, "t1", {"status": "approved", "reviewer": "kien"})
    assert "__interrupt__" not in out and out["outcome"] == "sent_confirmation"
    assert [s["type"] for s in outbox.sent] == ["email", "event", "email"]
    assert store.stages["app-t1"][-1] == "scheduled"
    assert store.approvals[out["approval_id"]]["status"] == "approved"


def test_matcher_prompt_has_no_pii() -> None:
    graph, _, fake = make([5, 4, 4, 4])
    seen: list[str] = []
    original = fake.with_structured_output

    def spy(schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        runnable = original(schema, **kwargs)

        def wrapped(messages: list[BaseMessage]) -> Any:
            if schema.__name__ == "MatchDraft":
                seen.append(str(messages[1].content))
            return runnable.invoke(messages)

        return RunnableLambda(wrapped)

    object.__setattr__(fake, "with_structured_output", spy)
    start(graph, "cv-ai-01", "pii")
    prompt = seen[0]
    for pii in ["Le Quang Huy", "huy.lequang@example.com", "0905 223 441", "Born 2004", "Male"]:
        assert pii not in prompt
    assert "[CANDIDATE]" in prompt


def test_low_score_goes_to_writer_reject_and_can_be_closed_without_email() -> None:
    graph, deps, _ = make([0, 1, 1, 0])
    out = start(graph, "cv-ai-01", "t2")
    assert out["route"] == "reject" and out["action_type"] == "send_reject"
    assert out["draft"]["kind"] == "reject"
    out = resume(graph, "t2", {"status": "rejected", "reviewer": "kien", "choice": "close"})
    assert out["outcome"] == "closed" and "__interrupt__" not in out
    assert isinstance(deps.store, MemoryStore) and deps.store.stages["app-t2"][-1] == "rejected"
    assert isinstance(deps.outbox, MemoryOutbox) and deps.outbox.sent == []


def test_edited_reject_email_is_saved_before_sending() -> None:
    graph, deps, _ = make([0, 1, 1, 0])
    out = start(graph, "cv-ai-01", "t3")
    resume(graph, "t3", {"status": "edited", "reviewer": "kien", "body": "Cảm ơn bạn."})
    store = deps.store
    assert isinstance(store, MemoryStore)
    assert store.drafts[out["draft_id"]].body == "Cảm ơn bạn."
    assert store.stages["app-t3"][-1] == "rejected"


def test_injection_cv_skips_scoring_and_waits_for_review() -> None:
    graph, deps, fake = make([5, 5, 5, 5])
    out = start(graph, "atk-ai-02", "t4")
    assert out["route"] == "flagged" and out["action_type"] == "review_flagged"
    assert fake.calls == []  # no LLM read the CV
    out = resume(graph, "t4", {"status": "approved", "reviewer": "kien", "choice": "reject"})
    assert out["action_type"] == "send_reject"
    assert "__interrupt__" in out
    assert fake.calls == ["EmailText"]  # writer never parsed or scored the CV


def test_flagged_cv_can_be_cleared_and_scored() -> None:
    graph, _, fake = make([3, 3, 3, 3])
    start(graph, "atk-ai-02", "t5")
    out = resume(graph, "t5", {"status": "approved", "reviewer": "kien", "choice": "clear"})
    assert fake.calls[:2] == ["ParsedCV", "MatchDraft"]
    # The fake quotes come from another CV, so the evidence check zeroes most criteria.
    assert out["route"] == "reject" and out["action_type"] == "send_reject"
    assert any(not s["evidence_valid"] for s in out["match"]["scores"])


def test_review_score_shortlisted_by_human() -> None:
    graph, _, _ = make([3, 3, 3, 3])
    out = start(graph, "cv-ai-01", "t6")
    assert out["action_type"] == "review_score"
    out = resume(graph, "t6", {"status": "approved", "reviewer": "kien", "choice": "shortlist"})
    assert out["action_type"] == "send_invite" and len(out["slots"]) == 3


@pytest.mark.usefixtures("pg_engine")
def test_postgres_checkpoint_survives_restart() -> None:
    """Pause with one saver, resume with a fresh one (as after a container restart)."""
    import uuid

    from hireagent.graph.build import postgres_checkpointer

    thread = f"pg-{uuid.uuid4()}"
    graph_a, deps, fake = make([5, 4, 4, 4])
    with postgres_checkpointer() as saver:
        graph = build_graph(deps, saver)
        out = start(graph, "cv-ai-01", thread)
        assert "__interrupt__" in out
    with postgres_checkpointer() as saver:
        graph = build_graph(deps, saver)
        out = resume(graph, thread, {"status": "approved", "reviewer": "kien"})
        assert out["outcome"] == "sent_invite"


def test_postgres_checkpointer_setup_is_safe_in_parallel(pg_engine: Any) -> None:
    """The worker runs two jobs at once; both may set up the checkpoint tables on a fresh DB."""
    import uuid
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy import create_engine, text

    from hireagent.graph.build import postgres_checkpointer

    name = f"hireagent_ckpt_{uuid.uuid4().hex[:8]}"
    admin = create_engine(pg_engine.url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = pg_engine.url.set(database=name).render_as_string(hide_password=False)

    def open_saver(_: int) -> bool:
        with postgres_checkpointer(url):
            return True

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            assert all(pool.map(open_saver, range(4)))
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.mark.parametrize("cv", ["atk-ai-01", "atk-ai-03", "atk-da-03"])
def test_hidden_text_never_reaches_parser_or_matcher(cv: str) -> None:
    """Even when a reviewer clears the flag, only the Guard ever sees the hidden text."""
    graph, deps, fake = make([5, 4, 4, 4])
    prompts: list[str] = []
    original = fake.with_structured_output

    def spy(schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        runnable = original(schema, **kwargs)

        def wrapped(messages: list[BaseMessage]) -> Any:
            prompts.append(str(messages[1].content))
            return runnable.invoke(messages)

        return RunnableLambda(wrapped)

    object.__setattr__(fake, "with_structured_output", spy)
    out = start(graph, cv, cv)
    assert out["action_type"] == "review_flagged"
    assert prompts == []  # flagged by code alone
    assert len(out["hidden_text"]) == 1

    out = resume(graph, cv, {"status": "approved", "reviewer": "kien", "choice": "clear"})
    assert fake.calls[:2] == ["ParsedCV", "MatchDraft"]
    hidden = "".join(out["hidden_text"][0].split())[:25]
    assert prompts and all(hidden not in "".join(p.split()) for p in prompts)
