"""Propose interview slots via the calendar (MCP `find_slots`). Read-only: nothing is booked
until the candidate picks one of them."""

from typing import Any

from hireagent.graph.deps import Deps
from hireagent.graph.state import ScreeningState


def scheduler_node(state: ScreeningState, deps: Deps) -> dict[str, Any]:
    # Runs paused before offered_slots existed only have the last proposal.
    offered = state.get("offered_slots", state.get("slots", []))
    # Ask for enough that the ones already offered can be dropped.
    slots = deps.calendar.find_slots(deps.interview_minutes, deps.slot_count + len(offered))
    found = [s.model_dump(mode="json") for s in slots]
    data = [s for s in found if s not in offered][: deps.slot_count]
    deps.store.audit("agent:scheduler", "propose_slots", state["application_id"], {"slots": data})
    return {"slots": data, "offered_slots": offered + data}
