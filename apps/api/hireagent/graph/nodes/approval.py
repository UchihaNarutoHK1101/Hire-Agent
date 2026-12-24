"""interrupt() and wait for human approval (HA-18).

Every outbound action and every unclear case stops here, and so does the wait for the
candidate to pick a slot (`await_reply` is the same node). The approvals API resumes the
thread with `Command(resume=Decision)`. The approval row is created once, before the
interrupt; on resume LangGraph re-runs this node from the top, so creating it is guarded
by the id already stored in state.
"""

from typing import Any, Literal

from langgraph.types import interrupt

from hireagent.graph.deps import Deps
from hireagent.graph.nodes.anonymizer import anonymize_text
from hireagent.graph.state import ActionType, Decision, ScreeningState
from hireagent.schemas.cv import ParsedCV
from hireagent.schemas.score import ReviewedExample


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
        "reviewer_scores": state.get("reviewer_scores"),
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


def reviewed_example(state: ScreeningState, decision: Decision) -> ReviewedExample | None:
    """What the Matcher can learn from this decision, or None when the reviewer agreed with it.

    Learns only from changed scores or an explicit "the AI's conclusion is wrong". Stopping an
    email says nothing about the score: the position may simply be filled.
    """
    match = state.get("match")
    if not match:
        return None
    before = state.get("reviewer_scores") or {s["criterion"]: s["score"] for s in match["scores"]}
    scores = {**before, **decision.get("scores", {})}
    wrong = decision.get("wrong_conclusion", False)
    if scores == before and not wrong:
        return None
    verdict: Literal["shortlist", "reject"] | None = None
    choice, action = decision.get("choice"), state.get("action_type")
    if choice == "shortlist" or choice == "reject":
        verdict = choice
    elif decision.get("status") != "rejected":
        verdict = (
            "shortlist"
            if action == "send_invite"
            else "reject"
            if action == "send_reject"
            else None
        )
    elif wrong:
        verdict = "reject" if action == "send_invite" else "shortlist"
    # Goes into prompts about other people, so a name in the reviewer's note must not.
    # A note for the Writer is about the email, not about the score.
    comment = None if choice == "rewrite" else decision.get("comment")
    reason = " ".join((comment or "").split())
    reason = anonymize_text(reason, ParsedCV.model_validate(state["parsed"]))[0]
    return ReviewedExample(
        id=state["application_id"],
        cv_text=state["anonymized_text"],
        scores=scores,
        verdict=verdict,
        reason=reason or None,
    )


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
    example = reviewed_example(state, decision)
    if example is None:
        return {"decision": decision}
    reviewer = decision.get("reviewer", "unknown")
    if deps.store.save_example(state["application_id"], example, reviewer):
        deps.store.audit(
            f"user:{reviewer}",
            "save_example",
            state["application_id"],
            {"scores": example.scores, "verdict": example.verdict, "reason": example.reason},
        )
    return {"decision": decision, "reviewer_scores": example.scores}
