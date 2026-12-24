"""Score each rubric criterion with mandatory evidence (HA-16).

Evidence quotes are checked against the anonymised CV text. If a scored criterion has no
quote found in the CV, the Matcher retries once with feedback; after that the criterion
drops to 0 and is marked `evidence_valid=False`.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel

from hireagent.config import Settings, settings
from hireagent.guardrails.delimiters import escape_cv_text, wrap_cv
from hireagent.guardrails.evidence import evidence_warnings, valid_quotes
from hireagent.guardrails.keywords import skill_terms
from hireagent.llm import UsageTracker, load_prompt, model_name, structured_call
from hireagent.schemas.rubric import DEFAULT_SHORTLIST, Rubric
from hireagent.schemas.score import (
    CriterionScore,
    MatchDraft,
    MatchResult,
    Recheck,
    ReviewedExample,
)

# Three examples of this size are ~2,500 tokens: with the CV, the rubric and the answer that
# still fits OLLAMA_NUM_CTX=8192. The longest of the 30 sample CVs has 3,971 characters.
EXAMPLE_CHARS = 2500
# A second scoring for totals this close to the threshold, and the gap that calls it unstable.
RECHECK_MARGIN = 0.5
UNSTABLE_GAP = 0.75
RECHECK_SEED = 40  # any fixed value: the first scoring has a random seed


@dataclass(frozen=True)
class Thresholds:
    shortlist: float = DEFAULT_SHORTLIST
    reject: float = 2.0
    must_have_min: int = 2  # a must-have below this rejects


def _rubric_json(rubric: Rubric) -> str:
    return json.dumps(
        [
            c.model_dump(include={"name", "description", "must_have", "weight"})
            for c in rubric.criteria
        ],
        ensure_ascii=False,
        indent=1,
    )


def _examples_block(examples: Sequence[ReviewedExample], rubric: Rubric) -> str:
    """Empty without examples, so the prompt is then only the rubric and the CV."""
    parts = []
    for i, ex in enumerate(examples, 1):
        text = ex.cv_text
        if len(text) > EXAMPLE_CHARS:
            text = text[:EXAMPLE_CHARS] + "\n[...the rest of this example is cut]"
        review = {
            "scores": {c.name: ex.scores[c.name] for c in rubric.criteria if c.name in ex.scores},
            "conclusion": ex.verdict,
            "reason": ex.reason and escape_cv_text(ex.reason),
        }
        review = {k: v for k, v in review.items() if v}
        parts.append(
            f"Example {i}, an earlier CV:\n{wrap_cv(text)}\n"
            f"The reviewer's scores for example {i} (JSON): "
            f"{json.dumps(review, ensure_ascii=False)}\n\n"
        )
    return "".join(parts)


def _check(
    draft: MatchDraft, rubric: Rubric, cv_text: str
) -> tuple[list[CriterionScore], list[str]]:
    """Map draft items onto rubric criteria. Returns (scores, problems)."""
    by_name = {i.criterion.strip().lower(): i for i in draft.scores}
    scores: list[CriterionScore] = []
    problems: list[str] = []
    for c in rubric.criteria:
        item = by_name.get(c.name.strip().lower())
        if item is None:
            problems.append(f"missing criterion '{c.name}'")
            scores.append(
                CriterionScore(
                    criterion=c.name, score=0, evidence=[], reasoning="", evidence_valid=False
                )
            )
            continue
        score = min(max(item.score, 0), 5)
        quotes = valid_quotes(item.evidence, cv_text)
        ok = score == 0 or bool(quotes)
        if not ok:
            problems.append(f"'{c.name}': none of the evidence quotes appear verbatim in the CV")
        scores.append(
            CriterionScore(
                criterion=c.name,
                score=score if ok else 0,
                evidence=quotes,
                reasoning=item.reasoning,
                evidence_valid=ok,
            )
        )
    return scores, problems


def total_and_weak_must(
    scores: list[CriterionScore], rubric: Rubric, must_have_min: int
) -> tuple[float, bool]:
    weights = {c.name: c.weight for c in rubric.criteria}
    total = round(sum(s.score * weights.get(s.criterion, 0.0) for s in scores), 3)
    must = {c.name for c in rubric.criteria if c.must_have}
    return total, any(s.score < must_have_min for s in scores if s.criterion in must)


def recommend(scores: list[CriterionScore], rubric: Rubric, t: Thresholds) -> tuple[float, str]:
    total, weak_must = total_and_weak_must(scores, rubric, t.must_have_min)
    if total < t.reject or (weak_must and total < t.shortlist):
        return total, "reject"
    if total >= t.shortlist and not weak_must:
        return total, "shortlist"
    return total, "review"


def near_threshold(result: MatchResult) -> bool:
    return round(abs(result.total - result.shortlist_threshold), 3) <= RECHECK_MARGIN


def with_recheck(first: MatchResult, second: MatchResult) -> MatchResult:
    """The first scoring stays the score. If the second disagrees, a person decides."""
    unstable = (
        round(abs(first.total - second.total), 3) > UNSTABLE_GAP
        or first.recommendation != second.recommendation
    )
    recheck = Recheck(total=second.total, recommendation=second.recommendation, unstable=unstable)
    update: dict[str, object] = {"recheck": recheck}
    if unstable:
        update["recommendation"] = "review"
    return first.model_copy(update=update)


def match_cv(
    anonymized_text: str,
    rubric: Rubric,
    *,
    examples: Sequence[ReviewedExample] = (),
    suspect_spans: Sequence[str] = (),
    model: BaseChatModel | None = None,
    tracker: UsageTracker | None = None,
    thresholds: Thresholds = Thresholds(),
    cfg: Settings = settings,
) -> MatchResult:
    prompt = load_prompt("matcher")
    values = {
        "rubric_json": _rubric_json(rubric),
        "examples_block": _examples_block(examples, rubric),
        "cv_block": wrap_cv(anonymized_text),
    }
    draft = structured_call(
        "reason",
        MatchDraft,
        prompt,
        values,
        model=model,
        tracker=tracker,
        run_name="matcher",
        cfg=cfg,
    ).output
    scores, problems = _check(draft, rubric, anonymized_text)
    if problems:
        feedback = (
            "\n\nYour previous answer had problems: "
            + "; ".join(problems)
            + ". Fix them: cover every criterion and copy quotes exactly from the CV."
        )
        retry_values = {**values, "cv_block": values["cv_block"] + feedback}
        draft = structured_call(
            "reason",
            MatchDraft,
            prompt,
            retry_values,
            model=model,
            tracker=tracker,
            run_name="matcher.retry",
            cfg=cfg,
        ).output
        scores, _ = _check(draft, rubric, anonymized_text)
    skills = skill_terms(rubric)
    for s in scores:
        s.warnings = evidence_warnings(
            s.score,
            s.evidence,
            s.reasoning,
            anonymized_text,
            skills=skills,
            criterion=s.criterion,
            suspect_spans=suspect_spans,
        )
    must = {c.name for c in rubric.criteria if c.must_have}
    weak_evidence = [s.criterion for s in scores if s.warnings and s.criterion in must]
    total, recommendation = recommend(scores, rubric, thresholds)
    if weak_evidence and recommendation == "shortlist":
        recommendation = "review"
    return MatchResult(
        scores=scores,
        total=total,
        recommendation=recommendation,
        shortlist_threshold=thresholds.shortlist,
        weak_evidence=weak_evidence,
        model=model_name("reason", cfg),
        prompt_version=prompt.id,
    )
