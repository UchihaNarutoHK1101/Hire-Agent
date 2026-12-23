"""Text embeddings from a local model on Ollama (bge-m3: multilingual, 1024 dimensions).

Always local, whatever LLM_PROVIDER is: indexing must not send CV text to a hosted API.
"""

from typing import Protocol

import httpx

from hireagent.config import Settings, settings
from hireagent.db.models import EMBEDDING_DIM

BATCH = 32


class EmbeddingError(RuntimeError):
    """The embedding model cannot be used right now (Ollama off, model not pulled, ...)."""


class Embedder(Protocol):
    def __call__(self, texts: list[str]) -> list[list[float]]: ...


class OllamaEmbedder:
    def __init__(self, cfg: Settings = settings) -> None:
        self.model = cfg.embedding_model
        self._url = f"{cfg.ollama_base_url.rstrip('/')}/api/embed"
        self._timeout = cfg.llm_timeout_s
        self._body = {
            "model": cfg.embedding_model,
            "keep_alive": cfg.ollama_keep_alive,
            # On the CPU by default: a second model on a small GPU would push the chat model out
            # of VRAM between every two CVs. A CV is a few dozen short texts.
            "options": {} if cfg.embedding_on_gpu else {"num_gpu": 0},
        }

    def __call__(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), BATCH):
            out.extend(self._embed(texts[i : i + BATCH]))
        return out

    def _embed(self, texts: list[str]) -> list[list[float]]:
        try:
            r = httpx.post(self._url, json={**self._body, "input": texts}, timeout=self._timeout)
            r.raise_for_status()
            vectors: list[list[float]] = r.json()["embeddings"]
        except httpx.HTTPStatusError as exc:
            hint = f"ollama pull {self.model}" if exc.response.status_code == 404 else ""
            raise EmbeddingError(f"{exc.response.text[:200]} {hint}".strip()) from exc
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise EmbeddingError(f"{type(exc).__name__}: {exc}"[:200]) from exc
        if len(vectors) != len(texts) or any(len(v) != EMBEDDING_DIM for v in vectors):
            raise EmbeddingError(f"{self.model} does not return {EMBEDDING_DIM}-dimension vectors")
        return vectors


def default_embedder(cfg: Settings = settings) -> Embedder | None:
    """None when EMBEDDING_MODEL is empty: candidate search is then keyword-only."""
    return OllamaEmbedder(cfg) if cfg.embedding_model else None
