"""MCP tools. Each module has plain functions taking a Connection (tested directly) and a
`register(mcp, ctx)` that exposes them as tools."""

from dataclasses import dataclass, field

from sqlalchemy import Engine

from hireagent_mcp.backends import CalendarBackend, MailBackend


@dataclass
class ToolContext:
    engine: Engine
    calendar: CalendarBackend
    mail: MailBackend
    timezone: str = "Asia/Ho_Chi_Minh"
    slot_hours: tuple[int, ...] = field(default=(9, 10, 14, 15))
