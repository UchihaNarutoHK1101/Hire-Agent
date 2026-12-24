"""Prompt-injection guard: runs before any LLM reads the CV.

The node wraps `guardrails.injection.detect`. A flagged CV skips scoring and goes to the
human review queue (conditional edge in HA-17).
"""

from langchain_core.language_models import BaseChatModel

from hireagent.guardrails.classifier import Classifier, default_classifier
from hireagent.guardrails.injection import detect
from hireagent.llm import UsageTracker
from hireagent.schemas.guard import InjectionVerdict
from hireagent.schemas.rubric import Rubric
from hireagent.services.pdf_text import ExtractedText


def guard_cv(
    extracted: ExtractedText,
    *,
    rubric: Rubric | None = None,
    classifier: Classifier | None = None,
    use_classifier: bool = True,
    judge_model: BaseChatModel | None = None,
    use_judge: bool = True,
    tracker: UsageTracker | None = None,
) -> InjectionVerdict:
    clf = (
        classifier if classifier is not None else (default_classifier() if use_classifier else None)
    )
    return detect(
        extracted.text,
        extracted.hidden_text,
        rubric=rubric,
        classifier=clf,
        judge_model=judge_model,
        use_judge=use_judge,
        tracker=tracker,
    )
