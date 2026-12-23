"""HA-40: a CV close to the threshold is scored twice; if the two disagree, a person decides."""

from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import Runnable, RunnableLambda

from hireagent.config import Settings
from hireagent.graph.deps import MemoryStore
from hireagent.graph.nodes.matcher import near_threshold, with_recheck
from hireagent.llm import LLMOutputError, get_chat_model
from hireagent.schemas import MatchDraft, MatchResult

from .test_graph import make, match_draft, start


def result(total: float, recommendation: Any, threshold: float = 3.5) -> MatchResult:
    return MatchResult(
        scores=[],
        total=total,
        recommendation=recommendation,
        shortlist_threshold=threshold,
        model="fake",
        prompt_version="p",
    )


@pytest.mark.parametrize(
    ("total", "threshold", "near"),
    [(4.0, 3.5, True), (4.01, 3.5, False), (3.0, 3.5, True), (2.6, 2.4, True), (3.5, 2.4, False)],
)
def test_near_the_threshold_of_the_job(total: float, threshold: float, near: bool) -> None:
    assert near_threshold(result(total, "review", threshold)) is near


@pytest.mark.parametrize(
    ("first", "second", "unstable"),
    [
        ((3.6, "shortlist"), (3.9, "shortlist"), False),
        ((3.6, "shortlist"), (3.4, "review"), True),  # small gap, other conclusion
        ((3.9, "shortlist"), (4.65, "shortlist"), False),  # exactly 0.75
        ((3.9, "shortlist"), (4.7, "shortlist"), True),
    ],
)
def test_unstable(first: Any, second: Any, unstable: bool) -> None:
    out = with_recheck(result(*first), result(*second))
    assert out.recheck is not None and out.recheck.unstable is unstable
    assert out.total == first[0]
    assert out.recommendation == ("review" if unstable else first[1])


def answer_in_turn(fake: BaseChatModel, drafts: list[MatchDraft | Exception]) -> None:
    original = fake.with_structured_output

    def scripted(schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        runnable = original(schema, **kwargs)

        def respond(messages: list[Any]) -> Any:
            out = runnable.invoke(messages)
            if schema.__name__ == "MatchDraft":
                draft = drafts.pop(0)
                if isinstance(draft, Exception):
                    raise draft
                out = {**out, "parsed": draft}
            return out

        return RunnableLambda(respond)

    object.__setattr__(fake, "with_structured_output", scripted)


def run(drafts: list[MatchDraft | Exception], **deps_changes: Any) -> tuple[Any, MemoryStore, Any]:
    graph, deps, fake = make([0, 0, 0, 0])
    for name, value in deps_changes.items():
        setattr(deps, name, value)
    answer_in_turn(fake, drafts)
    out = start(graph, "cv-ai-01", "r")
    assert isinstance(deps.store, MemoryStore)
    return out, deps.store, drafts


# Totals with the weights 3, 2, 1, 2 of the test rubric: 3.62, 3.0 and 4.38.
PASS, BELOW, HIGH = ([4, 4, 3, 3], [3, 3, 3, 3], [5, 4, 4, 4])


def test_two_different_scores_go_to_the_reviewer() -> None:
    out, store, left = run([match_draft(PASS), match_draft(BELOW)])
    assert out["action_type"] == "review_score" and left == []
    match = store.approvals[out["approval_id"]]["payload"]["match"]
    assert match["total"] == pytest.approx(3.625, abs=0.01)
    assert match["recheck"] == {"total": 3.0, "recommendation": "review", "unstable": True}
    assert "shortlisted" not in store.stages["app-r"]


def test_two_equal_scores_carry_on() -> None:
    out, _, left = run([match_draft(PASS), match_draft(PASS)])
    assert out["action_type"] == "send_invite" and left == []
    assert out["match"]["recheck"]["unstable"] is False


def test_far_from_the_threshold_or_turned_off_is_scored_once() -> None:
    out, _, left = run([match_draft(HIGH), match_draft(BELOW)])
    assert out["action_type"] == "send_invite" and len(left) == 1
    out, _, left = run([match_draft(PASS), match_draft(BELOW)], recheck=False)
    assert out["action_type"] == "send_invite" and len(left) == 1


def test_a_second_scoring_that_fails_keeps_the_first() -> None:
    out, store, _ = run([match_draft(PASS), LLMOutputError("bad json")])
    assert out["action_type"] == "send_invite" and out["match"]["recheck"] is None
    assert "recheck_failed" in [e["action"] for e in store.log]


def test_seed_reaches_ollama() -> None:
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    assert get_chat_model("reason", cfg, seed=7).seed == 7  # type: ignore[attr-defined]
    assert get_chat_model("reason", cfg).seed is None  # type: ignore[attr-defined]
