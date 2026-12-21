"""Score each rubric criterion with mandatory evidence (HA-16).

Evidence quotes are checked against the anonymised CV text. If a scored criterion has no
quote found in the CV, the Matcher retries once with feedback; after that the criterion
drops to 0 and is marked `evidence_valid=False`.
"""

import json
from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel

from hireagent.config import Settings, settings
from hireagent.guardrails.delimiters import wrap_cv
from hireagent.guardrails.evidence import valid_quotes
from hireagent.llm import UsageTracker, load_prompt, model_name, structured_call
from hireagent.schemas.rubric import Rubric
from hireagent.schemas.score import CriterionScore, MatchDraft, MatchResult


@dataclass(frozen=True)
class Thresholds:
    shortlist: float = 3.5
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


def recommend(scores: list[CriterionScore], rubric: Rubric, t: Thresholds) -> tuple[float, str]:
    weights = {c.name: c.weight for c in rubric.criteria}
    total = round(sum(s.score * weights.get(s.criterion, 0.0) for s in scores), 3)
    must = {c.name for c in rubric.criteria if c.must_have}
    weak_must = any(s.score < t.must_have_min for s in scores if s.criterion in must)
    if total < t.reject or (weak_must and total < t.shortlist):
        return total, "reject"
    if total >= t.shortlist and not weak_must:
        return total, "shortlist"
    return total, "review"


def match_cv(
    anonymized_text: str,
    rubric: Rubric,
    *,
    model: BaseChatModel | None = None,
    tracker: UsageTracker | None = None,
    thresholds: Thresholds = Thresholds(),
    cfg: Settings = settings,
) -> MatchResult:
    prompt = load_prompt("matcher")
    values = {"rubric_json": _rubric_json(rubric), "cv_block": wrap_cv(anonymized_text)}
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
    total, recommendation = recommend(scores, rubric, thresholds)
    return MatchResult(
        scores=scores,
        total=total,
        recommendation=recommendation,  # type: ignore[arg-type]
        model=model_name("reason", cfg),
        prompt_version=prompt.id,
    )
