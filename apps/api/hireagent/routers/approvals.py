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
from hireagent.graph.state import Decision
from hireagent.llm.health import llm_problem
from hireagent.routers.deps import get_graph_deps

router = APIRouter(prefix="/approvals", tags=["approvals"])

CHOICES: dict[str, set[str]] = {
    "review_flagged": {"clear", "reject"},
    "review_score": {"shortlist", "reject"},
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
    choice: Literal["shortlist", "reject", "clear"] | None = None
    # The reviewer's own scores, for the criteria they changed. Saved as an example for the job.
    scores: dict[str, Annotated[int, Field(ge=0, le=5)]] | None = None
    # With status=rejected on send_*: the AI's conclusion is wrong. Needs a comment to learn from.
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


def _check_correction(a: Approval, body: DecisionIn) -> None:
    match = (a.payload or {}).get("match") or {}
    unknown = set(body.scores or {}) - {s["criterion"] for s in match.get("scores", [])}
    if unknown:
        raise HTTPException(422, f"not scored criteria: {sorted(unknown)}")
    if body.wrong_conclusion:
        if not a.action_type.startswith("send_") or body.status != "rejected" or not match:
            raise HTTPException(422, "wrong_conclusion needs a scored CV and a stopped email")
        if not (body.comment or "").strip():
            raise HTTPException(422, "wrong_conclusion needs a comment with the reason")


@router.post("/{approval_id}/decision")
def decide(
    approval_id: uuid.UUID,
    body: DecisionIn,
    session: Annotated[Session, Depends(get_session)],
    deps: Annotated[Deps, Depends(get_graph_deps)],
) -> dict[str, Any]:
    """Sync route: FastAPI runs it in a thread, and the graph itself is synchronous."""
    from hireagent.graph.runtime import resume_run

    a = session.get(Approval, approval_id)
    if a is None:
        raise HTTPException(404, "approval not found")
    if a.status != ApprovalStatus.PENDING:
        raise HTTPException(409, f"approval already {a.status.value}")
    allowed = CHOICES.get(a.action_type)
    if allowed is not None and body.status != "rejected" and body.choice not in allowed:
        raise HTTPException(422, f"choice must be one of {sorted(allowed)}")
    _check_correction(a, body)
    app = session.get(Application, a.application_id)
    if app is None or not app.thread_id:
        raise HTTPException(409, "application has no graph thread")
    # Choices on review_* go on to parse, score or write an email. Check the LLM first, so a
    # stopped Ollama does not leave the approval decided and the run half done.
    if a.action_type.startswith("review_") and body.status != "rejected":
        problem = llm_problem()
        if problem:
            raise HTTPException(503, problem)
    decision = cast(Decision, body.model_dump(exclude_none=True))
    session.close()  # the store opens its own transactions
    out = resume_run(app.thread_id, decision, deps)
    return {
        "approval_id": str(approval_id),
        "outcome": out.get("outcome"),
        "next_action": out.get("action_type") if "__interrupt__" in out else None,
        "route": out.get("route"),
    }
