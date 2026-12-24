"""Sync client for the HireAgent MCP server, used by the graph's calendar and outbox.

One MCP session per call keeps it simple and safe across threads (graph nodes run in the
worker or in FastAPI's threadpool). Tool errors raise McpToolError.
"""

import json
from datetime import datetime
from typing import Any

import anyio
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from hireagent.config import settings
from hireagent.schemas.email import Slot, SlotTakenError


class McpToolError(RuntimeError):
    pass


class McpClient:
    def __init__(self, url: str | None = None, token: str | None = None) -> None:
        self.url = url or settings.mcp_server_url
        self.token = settings.mcp_auth_token if token is None else token

    async def acall(self, tool: str, args: dict[str, Any]) -> Any:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        async with (
            httpx.AsyncClient(headers=headers, timeout=30) as http,
            streamable_http_client(self.url, http_client=http) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            result = await session.call_tool(tool, args)
        if result.isError:
            raise McpToolError(" ".join(getattr(c, "text", "") for c in result.content))
        if result.structuredContent is not None:
            return result.structuredContent.get("result", result.structuredContent)
        return json.loads(getattr(result.content[0], "text", "null"))

    def call(self, tool: str, args: dict[str, Any]) -> Any:
        return anyio.run(self.acall, tool, args)


class McpCalendar:
    def __init__(self, client: McpClient | None = None) -> None:
        self.client = client or McpClient()

    def find_slots(self, duration_min: int, count: int) -> list[Slot]:
        raw = self.client.call("find_slots", {"duration_min": duration_min, "count": count})
        return [
            Slot(start=datetime.fromisoformat(s["start"]), end=datetime.fromisoformat(s["end"]))
            for s in raw
        ]


class McpOutbox:
    """The MCP server re-checks the approval in Postgres before each action."""

    def __init__(self, client: McpClient | None = None) -> None:
        self.client = client or McpClient()

    def send_email(self, draft_id: str, approval_id: str) -> str:
        out = self.client.call("send_draft", {"draft_id": draft_id, "approval_id": approval_id})
        return str(out["external_id"])

    def create_event(self, application_id: str, slot: Slot, approval_id: str) -> str:
        out = self.client.call(
            "create_event",
            {
                "application_id": application_id,
                "start": slot.start.isoformat(),
                "end": slot.end.isoformat(),
                "approval_id": approval_id,
            },
        )
        if out["status"] == "slot_taken":
            raise SlotTakenError(slot.start.isoformat())
        return str(out["event_id"])
