"""Is the LLM reachable? Used before steps that need it, and by the dashboard."""

from typing import Any

import httpx

from hireagent.config import Settings, settings


def llm_status(cfg: Settings = settings, timeout: float = 3.0) -> dict[str, Any]:
    """For Ollama: can we reach it, and are the configured models pulled. Hosted APIs are
    assumed reachable (a failed call reports itself)."""
    needed = sorted({cfg.llm_model_parse, cfg.llm_model_reason})
    if cfg.llm_provider != "ollama":
        return {
            "provider": cfg.llm_provider,
            "reachable": True,
            "models": needed,
            "missing": [],
        }
    base = cfg.ollama_base_url.rstrip("/")
    try:
        r = httpx.get(f"{base}/api/tags", timeout=timeout)
        r.raise_for_status()
        names = {m.get("name", "") for m in r.json().get("models", [])}
    except (httpx.HTTPError, ValueError) as exc:
        return {
            "provider": "ollama",
            "url": base,
            "reachable": False,
            "error": f"{type(exc).__name__}: {exc}"[:200],
            "models": needed,
            "missing": [],
        }
    missing = [n for n in needed if n not in names and f"{n}:latest" not in names]
    return {
        "provider": "ollama",
        "url": base,
        "reachable": True,
        "models": needed,
        "missing": missing,
    }


def llm_problem(cfg: Settings = settings) -> str | None:
    """A message for the reviewer when the LLM cannot be used right now, else None."""
    st = llm_status(cfg)
    if not st["reachable"]:
        return (
            f"Không kết nối được Ollama ở {st['url']}. Mở Ollama trên máy (ollama serve) "
            "rồi thử lại."
        )
    if st["missing"]:
        missing = ", ".join(st["missing"])
        return f"Ollama chưa có model {missing}. Chạy: ollama pull {st['missing'][0]}"
    return None


def is_connection_error(exc: BaseException) -> bool:
    """True if `exc` (or what caused it) is a failed connection, e.g. to Ollama."""
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, httpx.ConnectError | httpx.ConnectTimeout | ConnectionError):
            return True
        cur = cur.__cause__ or cur.__context__
    return False
