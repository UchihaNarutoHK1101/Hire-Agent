"""HA-11: client factory, cost, prompt loader, structured_call. No API key or network needed."""

from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel, SecretStr

from hireagent.config import Settings
from hireagent.llm import (
    LLMOutputError,
    LLMUsage,
    UsageTracker,
    get_chat_model,
    load_prompt,
    structured_call,
)
from hireagent.llm.pricing import cost_usd
from hireagent.llm.prompt_loader import parse_prompt
from hireagent.llm.tracing import get_callbacks


class Answer(BaseModel):
    label: str
    confidence: float


class FakeStructuredModel(BaseChatModel):
    """Returns queued (parsed, raw) pairs in the shape of `include_raw=True`."""

    responses: list[Any]
    seen: list[list[BaseMessage]] = []

    @property
    def _llm_type(self) -> str:
        return "fake"

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage("unused"))])

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        assert kwargs["method"] == "json_schema"
        assert kwargs["include_raw"] is True

        def respond(messages: list[BaseMessage]) -> dict[str, Any]:
            self.seen.append(messages)
            parsed = self.responses.pop(0)
            raw = AIMessage(
                "{}",
                usage_metadata={
                    "input_tokens": 1000,
                    "output_tokens": 200,
                    "total_tokens": 1200,
                    "input_token_details": {"cache_read": 400},
                },
            )
            return {"raw": raw, "parsed": parsed, "parsing_error": None}

        return RunnableLambda(respond)


PROMPT = parse_prompt(
    "classify",
    1,
    "Preamble ignored.\n# system\nYou classify.\n# user\n<cv_content>\n$cv\n</cv_content>\n",
)
CFG = Settings(
    llm_provider="anthropic",
    llm_model_parse="claude-haiku-5-5",
    llm_model_reason="claude-sonnet-5-5",
    anthropic_api_key=SecretStr("test-key"),
)


def test_cost_sonnet_with_cache_read() -> None:
    cost, priced = cost_usd(
        "claude-sonnet-5-5", input_tokens=1_000_000, output_tokens=100_000, cache_read_tokens=0
    )
    assert priced
    assert cost == pytest.approx(2.0 + 1.0)
    cached, _ = cost_usd(
        "claude-sonnet-5-5", input_tokens=1_000_000, output_tokens=0, cache_read_tokens=500_000
    )
    assert cached == pytest.approx(0.5 * 2.0 + 0.5 * 0.10)


def test_cost_haiku_long_prompt_tier() -> None:
    short, _ = cost_usd("claude-haiku-5-5", input_tokens=100_000, output_tokens=0)
    long, _ = cost_usd("claude-haiku-5-5", input_tokens=200_000, output_tokens=0)
    assert short == pytest.approx(0.01)
    assert long == pytest.approx(0.10)


def test_unknown_model_is_unpriced() -> None:
    assert cost_usd("llama3.2", input_tokens=10, output_tokens=10) == (0.0, False)


def test_usage_from_message_and_tracker() -> None:
    msg = AIMessage(
        "x",
        usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
    )
    usage = LLMUsage.from_message("claude-haiku-5-5", msg, latency_ms=12.5)
    assert (usage.input_tokens, usage.output_tokens) == (10, 5)
    tracker = UsageTracker()
    tracker.add(usage)
    tracker.add(LLMUsage.from_message("claude-haiku-5-5", AIMessage("no usage")))
    summary = tracker.summary()
    assert summary["calls"] == 2
    assert summary["input_tokens"] == 10
    assert summary["cost_usd"] == pytest.approx((10 * 0.10 + 5 * 0.50) / 1e6)


def test_parse_prompt_and_template_keeps_braces() -> None:
    assert PROMPT.id == "classify.v1"
    assert PROMPT.system == "You classify."
    rendered = PROMPT.render_user(cv='{"skills": ["python"]}')
    assert '{"skills": ["python"]}' in rendered
    with pytest.raises(KeyError):
        PROMPT.render_user()


def test_parse_prompt_requires_both_sections() -> None:
    with pytest.raises(ValueError):
        parse_prompt("bad", 1, "# system\nonly system")


def test_load_prompt_picks_highest_version(tmp_path: Path) -> None:
    for v in (1, 2, 10):
        (tmp_path / f"demo.v{v}.md").write_text(f"# system\nv{v}\n# user\nhi\n", encoding="utf-8")
    (tmp_path / "demo_other.v99.md").write_text("# system\nx\n# user\ny\n", encoding="utf-8")
    assert load_prompt("demo", prompts_dir=tmp_path).version == 10
    assert load_prompt("demo", 2, prompts_dir=tmp_path).system == "v2"
    with pytest.raises(FileNotFoundError):
        load_prompt("missing", prompts_dir=tmp_path)


def test_factory_builds_each_provider() -> None:
    from langchain_anthropic import ChatAnthropic
    from langchain_ollama import ChatOllama
    from langchain_openai import ChatOpenAI

    parse = get_chat_model("parse", CFG)
    reason = get_chat_model("reason", CFG)
    assert isinstance(parse, ChatAnthropic) and parse.model == "claude-haiku-5-5"
    assert isinstance(reason, ChatAnthropic) and reason.model == "claude-sonnet-5-5"
    assert parse.max_retries == CFG.llm_max_retries

    openai_cfg = Settings(
        llm_provider="openai", openai_api_key=SecretStr("k"), llm_model_parse="gpt-x"
    )
    assert isinstance(get_chat_model("parse", openai_cfg), ChatOpenAI)
    compatible = get_chat_model(
        "parse", openai_cfg.model_copy(update={"openai_base_url": "http://localhost:1234/v1"})
    )
    assert isinstance(compatible, ChatOpenAI)
    assert compatible.openai_api_base == "http://localhost:1234/v1"
    ollama_cfg = Settings(llm_provider="ollama", llm_model_parse="qwen3.5:9b")
    model = get_chat_model("parse", ollama_cfg)
    assert isinstance(model, ChatOllama) and model.base_url == ollama_cfg.ollama_base_url
    assert model.num_ctx == ollama_cfg.ollama_num_ctx
    assert model.reasoning is False and model.num_predict == 4096
    assert model.keep_alive == ollama_cfg.ollama_keep_alive
    reason_model = get_chat_model("reason", ollama_cfg)
    assert isinstance(reason_model, ChatOllama) and reason_model.reasoning is False
    thinking_cfg = ollama_cfg.model_copy(update={"ollama_reason_thinking": True})
    thinking_model = get_chat_model("reason", thinking_cfg)
    assert isinstance(thinking_model, ChatOllama)
    assert thinking_model.reasoning is None and thinking_model.num_predict == 8192


def test_ollama_defaults_fit_an_8gb_gpu() -> None:
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    assert (cfg.ollama_num_ctx, cfg.ollama_reason_thinking) == (8192, False)
    assert cfg.ollama_keep_alive == "30m"


def test_default_provider_is_local_ollama() -> None:
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    assert cfg.llm_provider == "ollama"
    assert cfg.llm_model_parse == "qwen3.5:9b"


def test_ollama_call_is_free_but_counted() -> None:
    cfg = Settings(_env_file=None, llm_provider="ollama")  # type: ignore[call-arg]
    fake = FakeStructuredModel(responses=[Answer(label="ok", confidence=1.0)], seen=[])
    result = structured_call("parse", Answer, PROMPT, {"cv": "x"}, model=fake, cfg=cfg)
    assert result.usage.model == "qwen3.5:9b"
    assert result.usage.input_tokens == 1000
    assert (result.usage.cost_usd, result.usage.priced) == (0.0, True)


def test_structured_call_returns_output_and_usage() -> None:
    fake = FakeStructuredModel(responses=[Answer(label="ok", confidence=0.9)], seen=[])
    tracker = UsageTracker()
    result = structured_call(
        "parse", Answer, PROMPT, {"cv": "Python dev"}, model=fake, tracker=tracker, cfg=CFG
    )
    assert result.output == Answer(label="ok", confidence=0.9)
    assert result.prompt_id == "classify.v1"
    assert result.usage.model == "claude-haiku-5-5"
    assert result.usage.cache_read_tokens == 400
    assert tracker.summary()["calls"] == 1
    system, user = fake.seen[0]
    assert system.content == "You classify."
    assert "<cv_content>\nPython dev\n</cv_content>" in str(user.content)


def test_structured_call_retries_invalid_output_then_succeeds() -> None:
    fake = FakeStructuredModel(
        responses=[{"label": "x"}, {"label": "ok", "confidence": 0.5}], seen=[]
    )
    tracker = UsageTracker()
    result = structured_call(
        "reason", Answer, PROMPT, {"cv": "x"}, model=fake, tracker=tracker, cfg=CFG
    )
    assert result.output.confidence == 0.5
    assert tracker.summary()["calls"] == 2  # failed attempt is still billed


def test_structured_call_raises_after_retries() -> None:
    fake = FakeStructuredModel(responses=[None, None], seen=[])
    with pytest.raises(LLMOutputError):
        structured_call("parse", Answer, PROMPT, {"cv": "x"}, model=fake, cfg=CFG)


def test_tracing_off_without_keys() -> None:
    assert get_callbacks(Settings(langfuse_public_key=None)) == []
