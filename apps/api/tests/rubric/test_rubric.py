"""HA-14: rubric validation and generation with a fake model."""

from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import ValidationError

from hireagent.config import Settings
from hireagent.llm import LLMOutputError
from hireagent.schemas import Criterion, Rubric, RubricDraft
from hireagent.services.rubric import generate_rubric

CFG = Settings(_env_file=None)  # type: ignore[call-arg]


def item(name: str, importance: int, must: bool = False) -> RubricDraft.Item:
    return RubricDraft.Item(
        name=name, description=f"{name} desc", importance=importance, must_have=must
    )


class FakeModel(BaseChatModel):
    drafts: list[RubricDraft]
    seen: list[Any] = []

    @property
    def _llm_type(self) -> str:
        return "fake"

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(""))])

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        def respond(messages: list[BaseMessage]) -> dict[str, Any]:
            self.seen.append(messages)
            return {"raw": AIMessage("{}"), "parsed": self.drafts.pop(0), "parsing_error": None}

        return RunnableLambda(respond)


def test_weights_normalise_to_one() -> None:
    draft = RubricDraft(criteria=[item("A", 5, True), item("B", 3), item("C", 1), item("D", 1)])
    rubric = draft.to_rubric()
    assert sum(c.weight for c in rubric.criteria) == pytest.approx(1.0, abs=1e-3)
    assert rubric.criteria[0].weight == pytest.approx(0.5)
    assert rubric.criteria[0].must_have


def test_rubric_size_and_unique_names() -> None:
    crit = [Criterion(name=f"c{i}", description="d", weight=1, must_have=False) for i in range(3)]
    with pytest.raises(ValidationError):
        Rubric(criteria=crit)
    dup = [Criterion(name="Python", description="d", weight=1, must_have=False)] * 4
    with pytest.raises(ValidationError):
        Rubric(criteria=dup)


def test_importance_is_clamped() -> None:
    draft = RubricDraft(criteria=[item("A", 9), item("B", 0), item("C", 5), item("D", 5)])
    weights = [c.weight for c in draft.to_rubric().criteria]
    assert weights == pytest.approx([5 / 16, 1 / 16, 5 / 16, 5 / 16], abs=1e-3)


def test_generate_retries_when_too_few_criteria() -> None:
    bad = RubricDraft(criteria=[item("A", 5), item("B", 3)])
    good = RubricDraft(criteria=[item(n, 3) for n in "ABCDE"])
    fake = FakeModel(drafts=[bad, good], seen=[])
    rubric, prompt_id = generate_rubric("JD text: Python, FastAPI", model=fake, cfg=CFG)
    assert len(rubric.criteria) == 5
    assert prompt_id == "rubric.v1"
    assert len(fake.seen) == 2
    assert "JD text: Python, FastAPI" in str(fake.seen[0][1].content)


def test_generate_gives_up() -> None:
    bad = RubricDraft(criteria=[item("A", 5)])
    fake = FakeModel(drafts=[bad, bad], seen=[])
    with pytest.raises(LLMOutputError):
        generate_rubric("JD", model=fake, cfg=CFG)


def test_too_many_criteria_are_trimmed_keeping_must_haves() -> None:
    items = [item(f"c{i}", 1) for i in range(9)] + [item("core", 2, True), item("key", 5)]
    rubric = RubricDraft(criteria=items).to_rubric()
    names = [c.name for c in rubric.criteria]
    assert len(names) == 8
    assert "core" in names and "key" in names
