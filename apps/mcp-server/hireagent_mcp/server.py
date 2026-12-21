"""FastMCP server over streamable HTTP (mcp SDK 1.x, `mcp.server.fastmcp`) (HA-22).

Tools: ATS (list_applications, get_candidate, update_stage, add_note), calendar
(find_slots, create_event, cancel_event) and gmail (create_draft, send_draft). Outbound
tools check `approvals.status` in Postgres themselves before acting.

Auth: clients send `Authorization: Bearer <MCP_AUTH_TOKEN>`. Empty token disables auth.

Run: `uv run python -m hireagent_mcp.server` -> MCP endpoint at http://<host>:8100/mcp
"""

import hmac
import logging

from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from pydantic import AnyHttpUrl
from starlette.requests import Request
from starlette.responses import JSONResponse

from hireagent_mcp.backends import CalendarBackend, MailBackend
from hireagent_mcp.config import Settings, settings
from hireagent_mcp.db import engine
from hireagent_mcp.tools import ToolContext, ats, calendar, gmail

log = logging.getLogger(__name__)


class StaticTokenVerifier:
    """Accepts exactly one shared token (compared in constant time)."""

    def __init__(self, token: str) -> None:
        self._token = token

    async def verify_token(self, token: str) -> AccessToken | None:
        if hmac.compare_digest(token, self._token):
            return AccessToken(token=token, client_id="hireagent-api", scopes=[])
        return None


def backends(cfg: Settings) -> tuple[CalendarBackend, MailBackend]:
    if cfg.mcp_backend == "google":
        from hireagent_mcp.backends.google import GoogleCalendar, GoogleMail

        return GoogleCalendar(), GoogleMail()
    from hireagent_mcp.backends.mock import MockCalendar, MockMail

    return MockCalendar(), MockMail()


def create_server(cfg: Settings = settings, ctx: ToolContext | None = None) -> FastMCP:
    auth_kwargs: dict[str, object] = {}
    if cfg.mcp_auth_token:
        auth_kwargs = {
            "token_verifier": StaticTokenVerifier(cfg.mcp_auth_token),
            "auth": AuthSettings(
                issuer_url=AnyHttpUrl(cfg.mcp_public_url),
                resource_server_url=AnyHttpUrl(f"{cfg.mcp_public_url}/mcp"),
                # The static verifier checks the whole token; there is no audience claim.
                validate_token_resource=False,
            ),
        }
    else:
        log.warning("MCP_AUTH_TOKEN is empty: MCP server runs without auth (dev only)")
    server = FastMCP(
        "hireagent",
        instructions="HireAgent tools: ATS, calendar and gmail (drafts; send needs approval).",
        host=cfg.mcp_host,
        port=cfg.mcp_port,
        **auth_kwargs,  # type: ignore[arg-type]
    )
    if ctx is None:
        cal, mail = backends(cfg)
        ctx = ToolContext(engine=engine(), calendar=cal, mail=mail, timezone=cfg.timezone)
    ats.register(server, ctx)
    calendar.register(server, ctx)
    gmail.register(server, ctx)

    @server.custom_route("/health", methods=["GET"])  # type: ignore[untyped-decorator]
    async def health(request: Request) -> JSONResponse:
        """Plain HTTP healthcheck for docker compose (not an MCP tool)."""
        return JSONResponse({"status": "ok", "backend": cfg.mcp_backend})

    return server


mcp = create_server()


def main() -> None:
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
