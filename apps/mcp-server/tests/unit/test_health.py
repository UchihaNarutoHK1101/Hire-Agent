"""Smoke test: the streamable HTTP app serves /health."""

from starlette.testclient import TestClient

from hireagent_mcp.server import mcp


def test_health() -> None:
    client = TestClient(mcp.streamable_http_app())
    assert client.get("/health").json() == {"status": "ok", "backend": "mock"}
