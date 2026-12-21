"""Langfuse tracing via the LangChain callback. Off unless both keys are set."""

from functools import cache
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler

from hireagent.config import Settings, settings


def tracing_enabled(cfg: Settings = settings) -> bool:
    return bool(cfg.langfuse_public_key and cfg.langfuse_secret_key)


@cache
def _handler() -> BaseCallbackHandler:
    from langfuse import Langfuse
    from langfuse.langchain import CallbackHandler

    assert settings.langfuse_secret_key is not None
    Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=settings.langfuse_base_url,
        environment=settings.app_env,
    )
    handler: BaseCallbackHandler = CallbackHandler()
    return handler


def get_callbacks(cfg: Settings = settings) -> list[Any]:
    """Callbacks to pass in `config={"callbacks": ...}` of every LLM call."""
    return [_handler()] if tracing_enabled(cfg) else []
