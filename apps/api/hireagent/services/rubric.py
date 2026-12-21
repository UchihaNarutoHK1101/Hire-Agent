"""HA-14: generate a rubric from a JD with the `reason` model.

The JD is written by the recruiter, so it is trusted input and skips the Guard.
"""

from langchain_core.language_models import BaseChatModel
from pydantic import ValidationError

from hireagent.config import Settings, settings
from hireagent.llm import LLMOutputError, UsageTracker, load_prompt, structured_call
from hireagent.schemas.rubric import Rubric, RubricDraft


def generate_rubric(
    jd_text: str,
    *,
    model: BaseChatModel | None = None,
    tracker: UsageTracker | None = None,
    cfg: Settings = settings,
    attempts: int = 2,
) -> tuple[Rubric, str]:
    """Returns (rubric, prompt_id). Retries when the draft breaks the 4-8 criteria rule."""
    prompt = load_prompt("rubric")
    error: Exception | None = None
    for _ in range(attempts):
        draft = structured_call(
            "reason",
            RubricDraft,
            prompt,
            {"jd_text": jd_text},
            model=model,
            tracker=tracker,
            run_name="rubric",
            cfg=cfg,
        ).output
        try:
            return draft.to_rubric(), prompt.id
        except ValidationError as exc:
            error = exc
    raise LLMOutputError(f"rubric: no valid rubric after {attempts} attempts") from error
