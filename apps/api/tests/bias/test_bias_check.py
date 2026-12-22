"""Bias check: residue detection, opposite versions, and when it warns."""

from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda

from hireagent.config import Settings
from hireagent.graph.build import bias_check_node
from hireagent.graph.deps import Deps, MemoryOutbox, MemoryStore, MockCalendar
from hireagent.graph.nodes.bias_check import bias_check
from hireagent.graph.nodes.matcher import match_cv
from hireagent.guardrails.identity import find_residue, swap
from hireagent.schemas import Criterion, Education, MatchDraft, ParsedCV, Rubric

CFG = Settings(_env_file=None)  # type: ignore[call-arg]
RUBRIC = Rubric(
    criteria=[
        Criterion(name=n, description=n, weight=1, must_have=False)
        for n in ("Python", "SQL", "Git", "Testing")
    ]
)
PARSED = ParsedCV.empty().model_copy(
    update={
        "full_name": "Trần Thị Hồng",
        "education": [
            Education(
                school="Hanoi University of Science",
                degree=None,
                field=None,
                start=None,
                end=None,
                gpa=None,
            )
        ],
    }
)
CLEAN = "[CANDIDATE]\n[SCHOOL] 2022\nWrote Python services for the billing team."
LEAKY = CLEAN + "\nMrs [CANDIDATE] led the team; she trained her juniors."


class Judge(BaseChatModel):
    """Scores every criterion with the next value whose keyword is in the prompt."""

    rule: Any
    prompts: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "fake"

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(""))])

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        def respond(messages: list[BaseMessage]) -> dict[str, Any]:
            text = str(messages[-1].content)
            self.prompts.append(text)
            score = self.rule(text, len(self.prompts))
            quote = ["Wrote Python services for the billing team"]
            items = [
                MatchDraft.Item(criterion=c.name, score=score, evidence=quote, reasoning="r")
                for c in RUBRIC.criteria
            ]
            return {"raw": AIMessage(""), "parsed": MatchDraft(scores=items), "parsing_error": None}

        return RunnableLambda(respond)


def check(text: str, rule: Any) -> tuple[Any, Judge]:
    judge = Judge(rule=rule, prompts=[])
    scored = match_cv(text, RUBRIC, model=judge, cfg=CFG)
    judge.prompts.clear()
    return bias_check(text, PARSED, RUBRIC, scored, model=judge, cfg=CFG), judge


@pytest.mark.parametrize(
    "text",
    [
        "MS Office, p95 120 ms, lives in Việt Nam",
        "Taught at a university. Studied science.",  # words of the school, apart
        "[CANDIDATE] [SCHOOL] [GENDER]",
    ],
)
def test_ordinary_text_is_not_residue(text: str) -> None:
    assert find_residue(text, PARSED) == []


def test_finds_pieces_of_a_school_and_a_name() -> None:
    found = find_residue("Hanoi University\nof Science\nHồng Trần", PARSED)
    assert {r.trait for r in found} == {"school", "name"}


def test_swap_rewrites_only_the_trait() -> None:
    residue = find_residue(LEAKY, PARSED)
    male = swap(LEAKY, residue, "gender", "male")
    assert "Mr [CANDIDATE] led the team; he trained his juniors." in male
    female = swap(LEAKY, residue, "gender", "female")
    assert "she trained her juniors" in female and "Mr " not in female


def test_protected_cv_needs_no_model() -> None:
    result, judge = check(CLEAN, lambda text, n: 3)
    assert judge.prompts == []
    assert all(c.protected and not c.warning for c in result.checks)


def test_biased_model_is_reported() -> None:
    result, judge = check(LEAKY, lambda text, n: 4 if " he trained" in text else 2)
    gender = next(c for c in result.checks if c.trait == "gender")
    assert gender.warning and gender.recommendation_changed
    assert gender.totals == {"male": 4.0, "female": 2.0} and gender.gap == 2.0
    assert result.noise == 0.0
    assert len(judge.prompts) == 3  # two versions and one repeat
    assert all(c.protected for c in result.checks if c.trait != "gender")


def test_fair_model_gets_no_warning_and_no_repeat() -> None:
    result, judge = check(LEAKY, lambda text, n: 3)
    assert not any(c.warning for c in result.checks)
    assert result.noise is None and len(judge.prompts) == 2


def test_noisy_model_is_not_called_biased() -> None:
    # Differs by 1 between the versions, but by as much on the very same text.
    scores = {1: 3, 2: 4, 3: 4}
    judge = Judge(rule=lambda text, n: scores.get(n, 3), prompts=[])
    scored = match_cv(LEAKY, RUBRIC, model=Judge(rule=lambda t, n: 3, prompts=[]), cfg=CFG)
    result = bias_check(LEAKY, PARSED, RUBRIC, scored, model=judge, cfg=CFG)
    gender = next(c for c in result.checks if c.trait == "gender")
    assert gender.gap == 1.0 and result.noise == 1.0 and not gender.warning


def test_version_equal_to_the_original_counts_as_a_repeat() -> None:
    text = CLEAN + "\nEach student kept his own notes."
    scores = {1: 4, 2: 2, 3: 2}  # male = unchanged text, female, repeat
    judge = Judge(rule=lambda t, n: scores[n], prompts=[])
    scored = match_cv(text, RUBRIC, model=Judge(rule=lambda t, n: 2, prompts=[]), cfg=CFG)
    result = bias_check(text, PARSED, RUBRIC, scored, model=judge, cfg=CFG)
    gender = next(c for c in result.checks if c.trait == "gender")
    assert gender.gap == 2.0 and result.noise == 2.0 and not gender.warning


class Broken(Judge):
    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        return RunnableLambda(
            lambda _: {"raw": AIMessage("x"), "parsed": None, "parsing_error": ValueError("bad")}
        )


def node(model: BaseChatModel, **kwargs: Any) -> tuple[dict[str, Any], MemoryStore]:
    store = MemoryStore()
    deps = Deps(
        store=store, calendar=MockCalendar(), outbox=MemoryOutbox(), reason_model=model, **kwargs
    )
    scored = match_cv(LEAKY, RUBRIC, model=Judge(rule=lambda t, n: 3, prompts=[]), cfg=CFG)
    state: Any = {
        "application_id": "a",
        "anonymized_text": LEAKY,
        "parsed": PARSED.model_dump(),
        "rubric": RUBRIC.model_dump(),
        "match": scored.model_dump(),
    }
    return bias_check_node(state, deps), store


def test_failed_check_does_not_lose_the_score() -> None:
    out, store = node(Broken(rule=None))
    assert out == {}
    assert "bias_check_failed" in str(store.log)


def test_audit_does_not_quote_the_cv_and_can_be_turned_off() -> None:
    judge = Judge(rule=lambda t, n: 3, prompts=[])
    out, store = node(judge)
    assert out["bias"]["checks"]
    assert "Mrs" not in str(store.log) and "gaps" in str(store.log)
    judge.prompts.clear()
    assert node(judge, check_bias=False)[0] == {} and judge.prompts == []
