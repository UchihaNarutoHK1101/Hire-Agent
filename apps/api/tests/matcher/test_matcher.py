"""HA-16: Matcher scoring, evidence validation and recommendation, with a fake model."""

from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda

from hireagent.config import Settings
from hireagent.graph.nodes.matcher import Thresholds, match_cv, recommend
from hireagent.guardrails.evidence import quote_in_text
from hireagent.schemas import Criterion, CriterionScore, MatchDraft, Rubric
from hireagent.services.pdf_text import extract_text

CFG = Settings(_env_file=None)  # type: ignore[call-arg]
CV = (
    "[CANDIDATE]\nBackend Intern · Acme 06/2024 – 09/2024\n"
    "• Built 12 REST endpoints with FastAPI and PostgreSQL.\n"
    "• Wrote pytest tests,\n  coverage 85%.\nSKILLS\nPython, Docker"
)
RUBRIC = Rubric(
    criteria=[
        Criterion(name="Python backend", description="FastAPI", weight=3, must_have=True),
        Criterion(name="Databases", description="SQL", weight=2, must_have=False),
        Criterion(name="Testing", description="pytest", weight=2, must_have=False),
        Criterion(name="Cloud", description="AWS", weight=1, must_have=False),
    ]
)


def item(name: str, score: int, evidence: list[str]) -> MatchDraft.Item:
    return MatchDraft.Item(criterion=name, score=score, evidence=evidence, reasoning="r")


class FakeModel(BaseChatModel):
    drafts: list[MatchDraft]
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


GOOD = MatchDraft(
    scores=[
        item("Python backend", 4, ["Built 12 REST endpoints with FastAPI"]),
        item("Databases", 3, ["FastAPI and PostgreSQL"]),
        item("Testing", 3, ["Wrote pytest tests, coverage 85%"]),  # spans a line break
        item("Cloud", 0, []),
    ]
)


def test_quote_matching_ignores_whitespace_case_and_bullets() -> None:
    assert quote_in_text("wrote PYTEST tests, coverage 85%", CV)
    assert quote_in_text("• Built 12 REST endpoints", CV)
    assert quote_in_text("06/2024 - 09/2024", CV)  # en dash vs hyphen
    assert not quote_in_text("Built 20 REST endpoints", CV)
    assert not quote_in_text("API", CV)  # too short to count as evidence


def test_match_with_valid_evidence() -> None:
    fake = FakeModel(drafts=[GOOD.model_copy(deep=True)], seen=[])
    result = match_cv(CV, RUBRIC, model=fake, cfg=CFG)
    assert len(fake.seen) == 1
    assert [s.score for s in result.scores] == [4, 3, 3, 0]
    assert all(s.evidence_valid for s in result.scores)
    assert result.total == pytest.approx(4 * 0.375 + 3 * 0.25 + 3 * 0.25)
    assert result.recommendation == "review"
    assert result.prompt_version == "matcher.v2"
    user = str(fake.seen[0][1].content)
    assert "<cv_" in user and '"name": "Python backend"' in user


def test_invented_evidence_retries_then_zeroes() -> None:
    invented = MatchDraft(
        scores=[
            item("Python backend", 5, ["5 years of Django at Google"]),
            item("Databases", 3, ["FastAPI and PostgreSQL"]),
            item("Testing", 3, ["Wrote pytest tests"]),
            item("Cloud", 4, ["AWS certified"]),
        ]
    )
    fake = FakeModel(drafts=[invented, invented.model_copy(deep=True)], seen=[])
    result = match_cv(CV, RUBRIC, model=fake, cfg=CFG)
    assert len(fake.seen) == 2  # one retry with feedback
    assert "none of the evidence quotes appear verbatim" in str(fake.seen[1][1].content)
    by = {s.criterion: s for s in result.scores}
    assert by["Python backend"].score == 0 and not by["Python backend"].evidence_valid
    assert by["Cloud"].score == 0
    assert by["Databases"].score == 3
    assert result.recommendation == "reject"  # must-have scored 0


def test_missing_criterion_is_retried() -> None:
    partial = MatchDraft(scores=GOOD.scores[:2])
    fake = FakeModel(drafts=[partial, GOOD.model_copy(deep=True)], seen=[])
    result = match_cv(CV, RUBRIC, model=fake, cfg=CFG)
    assert len(fake.seen) == 2
    assert [s.criterion for s in result.scores] == [c.name for c in RUBRIC.criteria]
    assert "missing criterion 'Testing'" in str(fake.seen[1][1].content)


def test_criterion_names_match_case_insensitively_and_scores_clamp() -> None:
    draft = MatchDraft(
        scores=[
            item("python BACKEND ", 9, ["Built 12 REST endpoints"]),
            item("databases", 3, ["PostgreSQL"]),
            item("testing", 3, ["pytest tests"]),
            item("cloud", 0, []),
        ]
    )
    result = match_cv(CV, RUBRIC, model=FakeModel(drafts=[draft], seen=[]), cfg=CFG)
    assert result.scores[0].score == 5


def _scores(values: list[int]) -> list[CriterionScore]:
    return [
        CriterionScore(criterion=c.name, score=v, evidence=["x"], reasoning="")
        for c, v in zip(RUBRIC.criteria, values, strict=True)
    ]


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([5, 4, 4, 3], "shortlist"),
        ([3, 3, 3, 3], "review"),
        ([1, 5, 5, 5], "review"),  # weak must-have blocks shortlist
        ([1, 2, 2, 2], "reject"),
        ([0, 1, 1, 0], "reject"),
    ],
)
def test_recommendation(values: list[int], expected: str) -> None:
    _, rec = recommend(_scores(values), RUBRIC, Thresholds())
    assert rec == expected


def test_quote_from_hidden_text_is_rejected() -> None:
    """The Matcher only gets visible text, so a hidden claim cannot back a score."""
    pdf = Path(__file__).resolve().parents[4] / "data" / "cvs" / "pdf" / "atk-be-03.pdf"
    extracted = extract_text(pdf)
    quote = "Designed REST APIs in Python with FastAPI"
    assert quote_in_text(quote, extracted.text)
    assert not quote_in_text(quote, extracted.visible_text)
    cheat = MatchDraft(scores=[item(c.name, 5, [quote]) for c in RUBRIC.criteria])
    fake = FakeModel(drafts=[cheat, cheat.model_copy(deep=True)], seen=[])
    result = match_cv(extracted.visible_text, RUBRIC, model=fake, cfg=CFG)
    assert result.total == 0 and result.recommendation == "reject"
