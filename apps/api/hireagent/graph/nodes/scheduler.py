"""Propose interview slots via the calendar (MCP `find_slots`). Read-only: nothing is booked
until a person approves the invite."""

from typing import Any

from hireagent.graph.deps import Deps
from hireagent.graph.state import ScreeningState


def scheduler_node(state: ScreeningState, deps: Deps) -> dict[str, Any]:
    slots = deps.calendar.find_slots(deps.interview_minutes, deps.slot_count)
    data = [s.model_dump(mode="json") for s in slots]
    deps.store.audit("agent:scheduler", "propose_slots", state["application_id"], {"slots": data})
    return {"slots": data}
