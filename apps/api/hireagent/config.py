"""pydantic-settings, reads .env."""

from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"

    database_url: str = "postgresql+psycopg://hireagent:hireagent@localhost:5432/hireagent"
    redis_url: str = "redis://localhost:6379/0"

    # Default is fully local (Ollama). Anthropic/OpenAI stay available for the E5 comparison.
    llm_provider: Literal["anthropic", "openai", "ollama"] = "ollama"
    llm_model_parse: str = "qwen3.5:9b"
    llm_model_reason: str = "qwen3.5:9b"
    llm_max_retries: int = 3
    llm_timeout_s: float = 120.0
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    # Any OpenAI-compatible server (LM Studio, vLLM, llama.cpp server, OpenRouter, ...) via
    # LLM_PROVIDER=openai. Empty: api.openai.com.
    openai_base_url: str | None = None
    ollama_base_url: str = "http://localhost:11434"
    # Ollama's default context (4096) is too small for a CV plus rubric. Measured prompts are
    # ~1-1.5k tokens and answers ~1-2k, so 8192 is enough and keeps qwen3.5:9b on an 8 GB GPU.
    ollama_num_ctx: int = 8192
    # Thinking for the `reason` role on Ollama. Off by default: on qwen3.5:9b the scoring call
    # thought until it hit the 8192-token cap (6+ minutes per call on an RTX 4060), and the
    # matcher already writes its reasoning per criterion. Turn on only with OLLAMA_NUM_CTX=16384.
    ollama_reason_thinking: bool = False
    # Keep the model loaded between CVs and while a reviewer decides (Ollama default: 5m).
    ollama_keep_alive: str = "30m"

    # Candidate search. Always on Ollama, so CV text stays local. Empty: keyword search only.
    embedding_model: str = "bge-m3"
    embedding_on_gpu: bool = False

    # Guard layer 2 (needs the `ml` dependency group). Empty string disables it.
    guard_classifier_model: str = "MinhNghia/Llama-Prompt-Guard-2-86M-vi"

    # Check every score for bias (graph node `bias_check`). Costs LLM calls only when the
    # anonymised CV still shows gender, school or name.
    bias_check: bool = True

    # Reviewer-scored CVs of the same job shown to the Matcher (HA-37). 0 turns it off.
    matcher_examples: int = 3

    # Score a CV close to the shortlist threshold twice (HA-40): one more LLM call for it.
    score_recheck: bool = True

    # Tracing is on only when both keys are set.
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "https://cloud.langfuse.com"

    # CV files the API may queue for screening must live under this folder.
    cv_dir: str = "data/cvs/pdf"
    # PDFs uploaded from the dashboard are saved here (named by SHA-256) and queued.
    upload_dir: str = "data/uploads"
    upload_max_mb: int = 5
    # Browser origins allowed to call the API (the Next.js dashboard).
    cors_origins: str = "http://localhost:3000"

    mcp_server_url: str = "http://localhost:8100/mcp"
    mcp_auth_token: str = ""


settings = Settings()
