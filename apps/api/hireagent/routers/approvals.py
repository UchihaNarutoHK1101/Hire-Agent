"""Approval queue and resume (HA-18): a decision resumes the graph with Command(resume=...)."""

import uuid
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from hireagent.db.models import Application, Approval, ApprovalStatus
from hireagent.db.session import get_session
from hireagent.graph.deps import Deps
from hireagent.graph.state import Choice, Decision
from hireagent.llm.health import llm_problem
from hireagent.routers.deps import get_graph_deps

router = APIRouter(prefix="/approvals", tags=["approvals"])

# What a reviewer can choose, by (action, whether they refused it). Refusing an email or a
# slot always says what to do instead, so no application is left without a next step.
CHOICES: dict[tuple[str, bool], set[str]] = {
    ("review_flagged", False): {"clear", "reject"},
    ("review_score", False): {"shortlist", "reject"},
    ("send_invite", True): {"rewrite", "new_slots", "reject"},
    ("send_reject", True): {"rewrite", "shortlist", "close"},
    ("confirm_slot", True): {"new_slots", "close"},
    ("send_confirmation", True): {"skip"},
}


class ApprovalOut(BaseModel):
    id: str
    application_id: str
    action_type: str
    status: str
    payload: dict[str, Any]
    reviewer: str | None
    decided_at: datetime | None
    candidate_name: str | None = None
    job_title: str | None = None
    file: str | None = None


class DecisionIn(BaseModel):
    status: Literal["approved", "rejected", "edited"]
    reviewer: str
    comment: str | None = None
    choice: Choice | None = None
    # The reviewer's own scores, for the criteria they changed. Saved as an example for the job.
    scores: dict[str, Annotated[int, Field(ge=0, le=5)]] | None = None
    # With the opposite choice on send_*: the AI's conclusion is wrong. Needs a comment.
    wrong_conclusion: bool | None = None
    subject: str | None = None
    body: str | None = None
    slot_index: int | None = None


def _out(session: Session, a: Approval) -> ApprovalOut:
    app = session.get(Application, a.application_id)
    return ApprovalOut(
        candidate_name=app.candidate.full_name if app else None,
        job_title=app.job.title if app else None,
        file=Path(app.candidate.raw_file_url).name if app and app.candidate.raw_file_url else None,
        id=str(a.id),
        application_id=str(a.application_id),
        action_type=a.action_type,
        status=a.status.value,
        payload=a.payload,
        reviewer=a.reviewer,
        decided_at=a.decided_at,
    )


@router.get("", response_model=list[ApprovalOut])
def list_approvals(
    session: Annotated[Session, Depends(get_session)], status: str = "pending"
) -> list[ApprovalOut]:
    rows = session.scalars(
        select(Approval).where(Approval.status == ApprovalStatus(status)).limit(200)
    ).all()
    return [_out(session, a) for a in rows]


@router.get("/{approval_id}", response_model=ApprovalOut)
def get_approval(
    approval_id: uuid.UUID, session: Annotated[Session, Depends(get_session)]
) -> ApprovalOut:
    a = session.get(Approval, approval_id)
    if a is None:
        raise HTTPException(404, "approval not found")
    return _out(session, a)


# The choice that says the AI's conclusion was wrong, by the email it led to (HA-37).
OPPOSITE = {"send_invite": "reject", "send_reject": "shortlist"}


def _check_correction(a: Approval, body: DecisionIn) -> None:
    match = a.payload.get("match") or {}
    if body.scores and a.action_type in ("confirm_slot", "send_confirmation"):
        raise HTTPException(422, "scores cannot be changed once the invitation went out")
    if body.scores and body.choice == "rewrite":
        # The comment would be the reason for the scores, and the Writer would put it in the email.
        raise HTTPException(422, "a rewrite cannot come with changed scores")
    unknown = set(body.scores or {}) - {s["criterion"] for s in match.get("scores", [])}
    if unknown:
        raise HTTPException(422, f"not scored criteria: {sorted(unknown)}")
    if body.wrong_conclusion:
        if not match or body.status != "rejected" or OPPOSITE.get(a.action_type) != body.choice:
            raise HTTPException(422, "wrong_conclusion needs a scored CV and the opposite choice")
        if not (body.comment or "").strip():
            raise HTTPException(422, "wrong_conclusion needs a comment with the reason")


def _check(a: Approval, body: DecisionIn) -> None:
    refused = body.status == "rejected"
    slots = a.payload.get("slots") or []
    allowed = CHOICES.get((a.action_type, refused))
    if allowed is not None and body.choice not in allowed:
        raise HTTPException(422, f"choice must be one of {sorted(allowed)}")
    if body.choice == "rewrite" and not (body.comment or "").strip():
        raise HTTPException(422, "rewrite needs a comment saying what to change")
    if a.action_type == "send_reject" and body.choice == "shortlist" and not a.payload.get("match"):
        raise HTTPException(422, "this CV was never scored, so it cannot be invited")
    if a.action_type == "send_invite" and not refused and not slots:
        raise HTTPException(422, "no slots to offer: choose new_slots or reject")
    picked = body.slot_index if body.slot_index is not None else -1
    if a.action_type == "confirm_slot" and not refused and not 0 <= picked < len(slots):
        raise HTTPException(422, "slot_index must be the slot the candidate picked")


@router.post("/{approval_id}/decision")
def decide(
    approval_id: uuid.UUID,
    body: DecisionIn,
    session: Annotated[Session, Depends(get_session)],
    deps: Annotated[Deps, Depends(get_graph_deps)],
) -> dict[str, Any]:
    """Sync route: FastAPI runs it in a thread, and the graph itself is synchronous."""
    from hireagent.graph.runtime import RunConflictError, resume_run

    a = session.get(Approval, approval_id)
    if a is None:
        raise HTTPException(404, "approval not found")
    if a.status != ApprovalStatus.PENDING:
        raise HTTPException(409, f"approval already {a.status.value}")
    _check(a, body)
    _check_correction(a, body)
    app = session.get(Application, a.application_id)
    if app is None or not app.thread_id:
        raise HTTPException(409, "application has no graph thread")
    # These choices go on to parse, score or write an email. Check the LLM first, so a stopped
    # Ollama does not leave the approval decided and the run half done.
    if body.choice not in (None, "close", "skip"):
        problem = llm_problem()
        if problem:
            raise HTTPException(503, problem)
    decision = cast(Decision, body.model_dump(exclude_none=True))
    session.close()  # the store opens its own transactions
    try:
        out = resume_run(app.thread_id, str(approval_id), decision, deps)
    except RunConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {
        "approval_id": str(approval_id),
        "outcome": out.get("outcome"),
        "next_action": out.get("action_type") if "__interrupt__" in out else None,
        "route": out.get("route"),
    }
