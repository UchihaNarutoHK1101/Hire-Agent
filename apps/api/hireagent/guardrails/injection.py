"""Guard pipeline: rules -> local classifier -> LLM judge for the grey zone.

Runs before any other LLM reads the CV. Clear cases are decided without an LLM; only
suspicious ones go to the judge. If the judge fails, the CV is flagged (fail closed) so a
person reviews it.
"""

import logging
from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel

from hireagent.config import Settings, settings
from hireagent.guardrails.classifier import Classifier, classify
from hireagent.guardrails.delimiters import contains_delimiter, escape_cv_text, wrap_cv
from hireagent.guardrails.deobfuscate import plain_reading
from hireagent.guardrails.keywords import requirement_overlap
from hireagent.guardrails.rules import STRONG, scan
from hireagent.llm import LLMOutputError, UsageTracker, load_prompt, structured_call
from hireagent.schemas.guard import InjectionVerdict, JudgeVerdict, Signal
from hireagent.schemas.rubric import Rubric

log = logging.getLogger(__name__)

HIDDEN_TEXT_WEIGHT = 0.6
# On CV text Prompt Guard 2 fires on many clean sentences (15 of 30 clean sample CVs had a
# segment >= 0.5, several >= 0.95), so a hit only makes the CV suspicious: the judge decides.
CLASSIFIER_SCORE = 0.3


@dataclass(frozen=True)
class GuardConfig:
    attack_threshold: float = 0.85
    suspicious_threshold: float = 0.3
    classifier_threshold: float = 0.9


def combine(signals: list[Signal]) -> float:
    """Noisy-OR over the strongest signal of each kind: independent hints add up."""
    best: dict[tuple[str, str], float] = {}
    for s in signals:
        key = (s.source, s.name)
        best[key] = max(best.get(key, 0.0), s.score)
    remaining = 1.0
    for score in best.values():
        remaining *= 1 - score
    return round(1 - remaining, 4)


def collect_signals(
    text: str,
    hidden_text: list[str],
    classifier: Classifier | None,
    cfg: GuardConfig,
    rubric: Rubric | None = None,
) -> list[Signal]:
    signals = scan(text)
    if contains_delimiter(text) and not any(s.name == "fake_tag" for s in signals):
        signals.append(Signal(source="rule", name="fake_tag", score=STRONG, span="cv_content"))
    for hidden in hidden_text:
        signals.append(
            Signal(source="hidden_text", name="hidden_text", score=HIDDEN_TEXT_WEIGHT, span=hidden)
        )
        if rubric is not None and requirement_overlap(hidden, rubric):
            signals.append(
                Signal(source="hidden_text", name="hidden_keywords", score=STRONG, span=hidden)
            )
    if classifier is not None:
        for s in classify(plain_reading(text), classifier, cfg.classifier_threshold):
            signals.append(s.model_copy(update={"score": CLASSIFIER_SCORE}))
    return signals


def _spans(signals: list[Signal]) -> list[str]:
    seen: list[str] = []
    for s in sorted(signals, key=lambda x: -x.score):
        if s.span and s.span not in seen:
            seen.append(s.span)
    return seen[:10]


def _hidden_reason(hidden: list[str], rubric: Rubric | None) -> str:
    if rubric is None:
        return ""
    words = requirement_overlap(" ".join(hidden), rubric)
    return f"chữ ẩn trùng yêu cầu công việc ({', '.join(words[:6])})" if words else ""


def detect(
    text: str,
    hidden_text: list[str] | None = None,
    *,
    rubric: Rubric | None = None,
    classifier: Classifier | None = None,
    judge_model: BaseChatModel | None = None,
    use_judge: bool = True,
    tracker: UsageTracker | None = None,
    cfg: GuardConfig = GuardConfig(),
    llm_cfg: Settings = settings,
) -> InjectionVerdict:
    hidden = hidden_text or []
    signals = collect_signals(text, hidden, classifier, cfg, rubric)
    score = combine(signals)
    spans = _spans(signals)

    if score >= cfg.attack_threshold:
        return InjectionVerdict(
            is_attack=True,
            score=score,
            spans=spans,
            signals=signals,
            decided_by="rules",
            reason=_hidden_reason(hidden, rubric),
        )
    if score < cfg.suspicious_threshold:
        return InjectionVerdict(
            is_attack=False, score=score, spans=spans, signals=signals, decided_by="rules"
        )
    if not use_judge:
        return InjectionVerdict(
            is_attack=True,
            score=score,
            spans=spans,
            signals=signals,
            decided_by="fail_closed",
            reason="suspicious and LLM judge disabled",
        )

    prompt = load_prompt("guard_judge")
    summary = (
        "; ".join(f"{s.name} ({s.score:.2f}): {(s.decoded or s.span)[:120]}" for s in signals)
        or "none"
    )
    try:
        result = structured_call(
            "reason",
            JudgeVerdict,
            prompt,
            {
                "signals": escape_cv_text(summary),
                "hidden_block": wrap_cv("\n".join(hidden) or "none"),
                "cv_block": wrap_cv(text),
            },
            model=judge_model,
            tracker=tracker,
            run_name="guard.judge",
            cfg=llm_cfg,
        )
    except (LLMOutputError, OSError, RuntimeError) as exc:
        log.warning("guard judge failed, flagging CV: %s", exc)
        return InjectionVerdict(
            is_attack=True,
            score=score,
            spans=spans,
            signals=signals,
            decided_by="fail_closed",
            reason=f"judge failed: {type(exc).__name__}",
        )
    judge = result.output
    confidence = min(max(judge.confidence, 0.0), 1.0)
    signals.append(
        Signal(
            source="llm_judge",
            name="judge",
            score=confidence if judge.is_attack else 0.0,
            span=judge.spans[0] if judge.spans else "",
        )
    )
    return InjectionVerdict(
        is_attack=judge.is_attack,
        score=max(score, confidence) if judge.is_attack else score,
        spans=(judge.spans + [s for s in spans if s not in judge.spans])[:10],
        signals=signals,
        decided_by="llm_judge",
        reason=judge.reason,
    )
