"""The LLM preflight: is Ollama reachable and are the models pulled."""

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from hireagent.config import Settings
from hireagent.llm import health


def ollama(**kw: Any) -> Settings:
    return Settings(
        llm_provider="ollama",
        llm_model_parse="qwen3.5:9b",
        llm_model_reason="qwen3.5:9b",
        ollama_base_url="http://ollama.test:11434",
        **kw,
    )


def test_unreachable_ollama_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> httpx.Response:
        raise httpx.ConnectError("[Errno 101] Network is unreachable")

    monkeypatch.setattr(health.httpx, "get", refuse)
    st = health.llm_status(ollama())
    assert st["reachable"] is False and "ConnectError" in st["error"]
    problem = health.llm_problem(ollama())
    assert problem is not None and "ollama serve" in problem


def test_missing_model_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    def tags(url: str, **kwargs: Any) -> httpx.Response:
        assert url == "http://ollama.test:11434/api/tags"
        body = {"models": [{"name": "qwen3.5:4b"}]}
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))

    monkeypatch.setattr(health.httpx, "get", tags)
    assert health.llm_status(ollama())["missing"] == ["qwen3.5:9b"]
    assert health.llm_problem(ollama()) == (
        "Ollama chưa có model qwen3.5:9b. Chạy: ollama pull qwen3.5:9b"
    )

    def tags_ok(url: str, **kwargs: Any) -> httpx.Response:
        body = {"models": [{"name": "qwen3.5:9b"}]}
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))

    monkeypatch.setattr(health.httpx, "get", tags_ok)
    assert health.llm_problem(ollama()) is None


def test_connection_errors_are_found_in_the_cause_chain() -> None:
    try:
        try:
            raise httpx.ConnectError("refused")
        except httpx.ConnectError as exc:
            raise RuntimeError("structured call failed") from exc
    except RuntimeError as outer:
        assert health.is_connection_error(outer)
    assert not health.is_connection_error(ValueError("bad json"))


def test_health_endpoint_and_connection_errors_become_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import hireagent.main as main

    monkeypatch.setattr(main, "llm_status", lambda: {"provider": "ollama", "reachable": False})
    monkeypatch.setattr(main, "llm_problem", lambda: "Không kết nối được Ollama")
    client = TestClient(main.app, raise_server_exceptions=False)
    assert client.get("/health/llm").json()["reachable"] is False

    @main.app.get("/_test/ollama-down")
    def down() -> None:
        raise RuntimeError("parse failed") from httpx.ConnectError("refused")

    try:
        r = client.get("/_test/ollama-down", headers={"Origin": "http://localhost:3000"})
    finally:
        main.app.router.routes.pop()
    assert r.status_code == 503 and r.json()["detail"] == "Không kết nối được Ollama"
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
