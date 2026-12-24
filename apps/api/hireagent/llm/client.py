"""Chat model factory and structured calls.

`role="parse"` is extraction work, `role="reason"` scoring and writing. Both default to
Qwen3.5 9B on Ollama; with LLM_PROVIDER=anthropic they map to Haiku 5.5 and Sonnet 5.5.
The provider comes from LLM_PROVIDER, so nodes never import a vendor SDK directly.
"""

import time
from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, ValidationError

from hireagent.config import Settings, settings
from hireagent.llm.prompt_loader import Prompt
from hireagent.llm.tracing import get_callbacks
from hireagent.llm.usage import LLMUsage, UsageTracker

Role = Literal["parse", "reason"]

# Max tokens of a structured answer from Ollama when thinking is off.
OLLAMA_ANSWER_CAP = 4096


class LLMOutputError(RuntimeError):
    """The model answered, but not with output that validates against the schema."""


def model_name(role: Role, cfg: Settings = settings) -> str:
    return cfg.llm_model_parse if role == "parse" else cfg.llm_model_reason


def get_chat_model(
    role: Role, cfg: Settings = settings, max_tokens: int = 8192, seed: int | None = None
) -> BaseChatModel:
    """Build the chat model for `role`. Network errors, 429 and 5xx retry inside the SDK.
    `seed` is for Ollama; the hosted APIs sample differently on every call anyway."""
    name = model_name(role, cfg)
    if cfg.llm_provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        kwargs: dict[str, Any] = {}
        if cfg.anthropic_api_key is not None:
            kwargs["api_key"] = cfg.anthropic_api_key
        return ChatAnthropic(
            model_name=name,
            max_tokens_to_sample=max_tokens,
            max_retries=cfg.llm_max_retries,
            timeout=cfg.llm_timeout_s,
            **kwargs,
        )
    if cfg.llm_provider == "openai":
        from langchain_openai import ChatOpenAI

        kwargs = {"api_key": cfg.openai_api_key} if cfg.openai_api_key is not None else {}
        if cfg.openai_base_url:
            kwargs["base_url"] = cfg.openai_base_url
        return ChatOpenAI(
            model=name,
            max_completion_tokens=max_tokens,
            max_retries=cfg.llm_max_retries,
            timeout=cfg.llm_timeout_s,
            **kwargs,
        )
    from langchain_ollama import ChatOllama

    # Parsing is extraction: thinking only adds latency. Reasoning keeps the model default
    # only with OLLAMA_REASON_THINKING=true.
    thinking = role == "reason" and cfg.ollama_reason_thinking
    return ChatOllama(
        model=name,
        base_url=cfg.ollama_base_url,
        # Without thinking a structured answer is 1-2k tokens; the lower cap bounds a call that
        # loops (Ollama streams, so LLM_TIMEOUT_S does not stop a long answer).
        num_predict=max_tokens if thinking else min(max_tokens, OLLAMA_ANSWER_CAP),
        num_ctx=cfg.ollama_num_ctx,
        seed=seed,
        reasoning=None if thinking else False,
        keep_alive=cfg.ollama_keep_alive,
        client_kwargs={"timeout": cfg.llm_timeout_s},
    )


@dataclass(frozen=True)
class StructuredResult[T: BaseModel]:
    output: T
    usage: LLMUsage
    prompt_id: str


def build_messages(prompt: Prompt, **values: str) -> list[BaseMessage]:
    return [SystemMessage(prompt.system), HumanMessage(prompt.render_user(**values))]


def structured_call[T: BaseModel](
    role: Role,
    schema: type[T],
    prompt: Prompt,
    values: dict[str, str],
    *,
    model: BaseChatModel | None = None,
    tracker: UsageTracker | None = None,
    run_name: str | None = None,
    cfg: Settings = settings,
    output_retries: int = 1,
) -> StructuredResult[T]:
    """Call the model with native structured output (JSON schema) and validate into `schema`.

    Every attempt is counted in `tracker`, including ones whose output fails validation.
    """
    chat = model if model is not None else get_chat_model(role, cfg)
    name = model_name(role, cfg)
    runnable = chat.with_structured_output(schema, method="json_schema", include_raw=True)
    messages = build_messages(prompt, **values)
    config: dict[str, Any] = {
        "callbacks": get_callbacks(cfg),
        "run_name": run_name or prompt.id,
        "metadata": {"prompt_id": prompt.id, "role": role},
    }
    last_error: Exception | None = None
    for _ in range(output_retries + 1):
        start = time.perf_counter()
        result: Any = runnable.invoke(messages, config=config)  # type: ignore[arg-type]
        latency_ms = (time.perf_counter() - start) * 1000
        usage = LLMUsage.from_message(
            name, result.get("raw"), latency_ms, local=cfg.llm_provider == "ollama"
        )
        if tracker is not None:
            tracker.add(usage)
        parsed = result.get("parsed")
        error = result.get("parsing_error")
        if parsed is not None and error is None:
            output = parsed if isinstance(parsed, schema) else _validate(schema, parsed)
            if output is not None:
                return StructuredResult(output, usage, prompt.id)
            error = LLMOutputError(f"output does not match {schema.__name__}")
        last_error = error
    raise LLMOutputError(f"{prompt.id}: no valid {schema.__name__} output") from last_error


def _validate[T: BaseModel](schema: type[T], data: Any) -> T | None:
    try:
        return schema.model_validate(data)
    except ValidationError:
        return None
