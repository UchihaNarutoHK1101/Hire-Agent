"""Matcher output: one CriterionScore per rubric criterion, plus the weighted total."""

from typing import Literal

from pydantic import BaseModel, Field

from hireagent.schemas.rubric import DEFAULT_SHORTLIST

# Why a score looks higher than its evidence (guardrails/evidence.py).
EvidenceWarning = Literal["short_quote", "skill_not_quoted", "suspect_text"]


class CriterionScore(BaseModel):
    criterion: str
    score: int = Field(ge=0, le=5)
    evidence: list[str] = Field(description="Verbatim quotes from the CV")
    reasoning: str
    evidence_valid: bool = True  # False when the model's quotes were not found in the CV
    warnings: list[EvidenceWarning] = Field(default_factory=list)


class ReviewedExample(BaseModel):
    """A CV of the same job as the reviewer scored it (HA-37)."""

    id: str
    cv_text: str = Field(description="Anonymised")
    scores: dict[str, int]
    verdict: Literal["shortlist", "reject"] | None = None
    reason: str | None = None


class Recheck(BaseModel):
    """The second scoring of a CV close to the threshold (HA-40)."""

    total: float
    recommendation: Literal["shortlist", "review", "reject"]
    unstable: bool  # too far from the first scoring, or another conclusion


class MatchResult(BaseModel):
    scores: list[CriterionScore]
    total: float = Field(ge=0, le=5, description="Weighted mean of criterion scores")
    recommendation: Literal["shortlist", "review", "reject"]
    shortlist_threshold: float = DEFAULT_SHORTLIST  # the one in force when this was scored
    # Must-have criteria with a warning: such a CV is never shortlisted without a person.
    weak_evidence: list[str] = Field(default_factory=list)
    recheck: Recheck | None = None
    model: str
    prompt_version: str


class MatchDraft(BaseModel):
    """LLM output. All fields required so small local models fill every criterion."""

    class Item(BaseModel):
        criterion: str = Field(description="Criterion name exactly as given")
        score: int = Field(description="0 to 5")
        evidence: list[str] = Field(
            description="Short verbatim quotes copied from the CV; empty if score is 0"
        )
        reasoning: str = Field(description="One or two sentences")

    scores: list[Item]


class InterviewQuestions(BaseModel):
    """What the LLM returns for the interviewer (HA-41)."""

    class Item(BaseModel):
        criterion: str = Field(description="Criterion name exactly as given")
        question: str = Field(description="One open question for the candidate")

    questions: list[Item]
