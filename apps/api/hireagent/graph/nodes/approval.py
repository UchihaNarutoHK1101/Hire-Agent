"""interrupt() and wait for human approval (HA-18).

Every outbound action and every unclear case stops here, and so does the wait for the
candidate to pick a slot (`await_reply` is the same node). The approvals API resumes the
thread with `Command(resume=Decision)`. The approval row is created once, before the
interrupt; on resume LangGraph re-runs this node from the top, so creating it is guarded
by the id already stored in state.
"""

from typing import Any

from langgraph.types import interrupt

from hireagent.graph.deps import Deps
from hireagent.graph.state import ActionType, Decision, ScreeningState


def action_for(state: ScreeningState) -> ActionType:
    route = state.get("route")
    if route == "flagged":
        return "review_flagged"
    if route == "review":
        return "review_score"
    draft = state.get("draft") or {}
    if draft.get("kind") == "follow_up":
        return "send_confirmation"
    return "send_invite" if draft.get("kind") == "invite" else "send_reject"


def prepare_approval(
    state: ScreeningState, deps: Deps, action: ActionType | None = None
) -> dict[str, Any]:
    """Separate node so the approval row exists before the graph pauses."""
    action = action or action_for(state)
    payload: dict[str, Any] = {
        "action_type": action,
        "route": state.get("route"),
        "match": state.get("match"),
        "bias": state.get("bias"),
        "injection": state.get("injection"),
        "draft": state.get("draft"),
        "draft_id": state.get("draft_id"),
        "slots": state.get("slots"),
        "notice": state.get("notice"),
    }
    approval_id = deps.store.create_approval(state["application_id"], action, payload)
    deps.store.audit(
        "agent:approval", "request_approval", approval_id, {"action": action}, entity="approval"
    )
    return {"approval_id": approval_id, "action_type": action, "decision": {}, "notice": None}


def approval_node(state: ScreeningState, deps: Deps) -> dict[str, Any]:
    decision: Decision = interrupt(
        {
            "approval_id": state["approval_id"],
            "action_type": state["action_type"],
            "application_id": state["application_id"],
        }
    )
    deps.store.record_decision(state["approval_id"], dict(decision))
    deps.store.audit(
        f"user:{decision.get('reviewer', 'unknown')}",
        f"decision_{decision.get('status')}",
        state["approval_id"],
        dict(decision),
        entity="approval",
    )
    return {"decision": decision}
