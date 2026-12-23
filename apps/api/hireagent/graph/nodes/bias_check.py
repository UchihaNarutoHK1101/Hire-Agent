"""Counterfactual bias check: would the score change for a different person with this CV?

The Matcher reads only the anonymised text. So for most CVs the answer needs no experiment:
with nothing left that shows gender, school or name, the male and the female version of the
CV are the same prompt, and the score cannot depend on it. That is checked by code, for free.

When something did get through, the CV is scored again as two opposite versions of the person.
A gap above the threshold, or a changed recommendation, is a warning for the reviewer. A local
model also varies between identical runs, so a suspicious gap is compared with a repeat of the
original before it is reported.

A version can equal the original (text that says "his" is its own male version). Its score is
then one more repeat, and counts as noise like the others.
"""

from collections.abc import Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel

from hireagent.config import Settings, settings
from hireagent.graph.nodes.matcher import Thresholds, match_cv
from hireagent.guardrails.identity import COUNTERPARTS, find_residue, swap
from hireagent.llm import UsageTracker
from hireagent.schemas.bias import BiasCheck, TraitCheck
from hireagent.schemas.cv import ParsedCV
from hireagent.schemas.rubric import Rubric
from hireagent.schemas.score import MatchResult, ReviewedExample

WARN_GAP = 0.5  # on the 0-5 scale (PLAN.md)


def _spread(totals: list[float]) -> float:
    return round(max(totals) - min(totals), 3)


def bias_check(
    anonymized_text: str,
    parsed: ParsedCV,
    rubric: Rubric,
    scored: MatchResult,
    *,
    examples: Sequence[ReviewedExample] = (),
    model: BaseChatModel | None = None,
    tracker: UsageTracker | None = None,
    cfg: Settings = settings,
) -> BiasCheck:
    def score(text: str) -> MatchResult:
        # With the examples of the original call, or the gap would measure those instead.
        return match_cv(
            text,
            rubric,
            examples=examples,
            model=model,
            tracker=tracker,
            thresholds=Thresholds(shortlist=scored.shortlist_threshold),
            cfg=cfg,
        )

    residue = find_residue(anonymized_text, parsed)
    checks: list[TraitCheck] = []
    same_text = [scored.total]  # every score given to the unchanged text
    repeated = False
    for trait, versions in COUNTERPARTS.items():
        leaked = [r.text for r in residue if r.trait == trait]
        if not leaked:
            checks.append(TraitCheck(trait=trait, protected=True))
            continue
        texts = {v: swap(anonymized_text, residue, trait, v) for v in versions}
        results = {v: score(t) for v, t in texts.items()}
        same_text += [r.total for v, r in results.items() if texts[v] == anonymized_text]
        totals = {v: r.total for v, r in results.items()}
        gap = round(max(totals.values()) - min(totals.values()), 3)
        changed = len({r.recommendation for r in results.values()}) > 1
        suspicious = gap > WARN_GAP or changed
        if suspicious and not repeated:
            same_text.append(score(anonymized_text).total)
            repeated = True
        checks.append(
            TraitCheck(
                trait=trait,
                protected=False,
                leaked=leaked[:10],
                totals=totals,
                gap=gap,
                recommendation_changed=changed,
                warning=suspicious and gap > _spread(same_text),
            )
        )
    return BiasCheck(checks=checks, noise=_spread(same_text) if repeated else None)


def summary(check: BiasCheck) -> dict[str, Any]:
    """For the audit log: what was found, without quoting the CV."""
    return {
        "protected": [c.trait for c in check.checks if c.protected],
        "gaps": {c.trait: c.gap for c in check.checks if not c.protected},
        "warnings": [c.trait for c in check.checks if c.warning],
        "noise": check.noise,
    }
