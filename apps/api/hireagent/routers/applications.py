"""Candidate detail (HA-29) and pipeline metrics (HA-31) for the dashboard."""

import uuid
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from hireagent.config import settings
from hireagent.db.models import (
    Application,
    Approval,
    ApprovalStatus,
    AuditLog,
    Candidate,
    EmailDraft,
    Job,
    Score,
    ScoreExample,
)
from hireagent.db.session import get_session
from hireagent.schemas import BiasCheck
from hireagent.worker import candidate_file

router = APIRouter(tags=["applications"])


class AuditOut(BaseModel):
    ts: datetime
    actor: str
    action: str
    output: dict[str, Any] | None


class ApplicationDetail(BaseModel):
    id: str
    job_id: str
    job_title: str
    stage: str
    file: str | None
    candidate: dict[str, Any]
    raw_text: str | None
    injection_flag: bool
    injection: dict[str, Any] | None
    rubric: list[dict[str, Any]]
    score: dict[str, Any] | None
    # What the reviewer corrected; the Matcher learns from it (HA-37).
    example: dict[str, Any] | None
    interview_questions: list[dict[str, str]]
    drafts: list[dict[str, Any]]
    approvals: list[dict[str, Any]]
    audit: list[AuditOut]


@router.get("/applications/{application_id}", response_model=ApplicationDetail)
def get_application(
    application_id: uuid.UUID, session: Annotated[Session, Depends(get_session)]
) -> ApplicationDetail:
    app = session.get(Application, application_id)
    if app is None:
        raise HTTPException(404, "application not found")
    cand: Candidate = app.candidate
    job: Job = app.job
    score = session.scalars(
        select(Score)
        .where(Score.application_id == application_id)
        .order_by(Score.created_at.desc())
        .limit(1)
    ).first()
    example = session.scalars(
        select(ScoreExample).where(ScoreExample.application_id == application_id)
    ).first()
    approvals = session.scalars(
        select(Approval).where(Approval.application_id == application_id)
    ).all()
    entity_ids = [str(application_id), *(str(a.id) for a in approvals)]
    audit = session.scalars(
        select(AuditLog).where(AuditLog.entity_id.in_(entity_ids)).order_by(AuditLog.id).limit(500)
    ).all()
    injection = next((a.output for a in reversed(audit) if a.action == "check_injection"), None)
    drafts = session.scalars(
        select(EmailDraft).where(EmailDraft.application_id == application_id)
    ).all()
    parsed = cand.parsed or {}
    return ApplicationDetail(
        id=str(app.id),
        job_id=str(job.id),
        job_title=job.title,
        stage=app.stage.value,
        file=Path(cand.raw_file_url).name if cand.raw_file_url else None,
        candidate={
            "name": cand.full_name,
            "email": cand.email,
            "phone": cand.phone,
            "parsed": parsed,
        },
        raw_text=cand.raw_text,
        injection_flag=cand.injection_flag,
        injection=injection,
        rubric=list(job.rubric or []),
        score=None
        if score is None
        else {
            "total": score.total,
            "shortlist_threshold": score.shortlist_threshold,
            "per_criterion": score.per_criterion,
            "model": score.model,
            "prompt_version": score.prompt_version,
            "bias_check": score.bias_check,
            "created_at": score.created_at.isoformat(),
        },
        example=None
        if example is None
        else {
            "scores": example.scores,
            "verdict": example.verdict,
            "reason": example.reason,
            "reviewer": example.reviewer,
        },
        interview_questions=app.interview_questions or [],
        drafts=[
            {
                "id": str(d.id),
                "kind": d.kind.value,
                "subject": d.subject,
                "body": d.body,
                "status": d.status.value,
            }
            for d in drafts
        ],
        approvals=[
            {
                "id": str(a.id),
                "action_type": a.action_type,
                "status": a.status.value,
                "reviewer": a.reviewer,
                "decided_at": a.decided_at.isoformat() if a.decided_at else None,
            }
            for a in approvals
        ],
        audit=[AuditOut(ts=a.ts, actor=a.actor, action=a.action, output=a.output) for a in audit],
    )


@router.get("/applications/{application_id}/file")
def application_file(
    application_id: uuid.UUID, session: Annotated[Session, Depends(get_session)]
) -> FileResponse:
    """The candidate's original PDF, for the dashboard to render as it looks."""
    app = session.get(Application, application_id)
    if app is None:
        raise HTTPException(404, "application not found")
    try:
        path = candidate_file(app.candidate.raw_file_url)
    except (LookupError, FileNotFoundError):
        raise HTTPException(404, "CV file not found") from None
    roots = [Path(settings.cv_dir).resolve(), Path(settings.upload_dir).resolve()]
    if not any(path.is_relative_to(root) for root in roots) or path.suffix.lower() != ".pdf":
        raise HTTPException(404, "CV file not found")
    return FileResponse(
        path,
        media_type="application/pdf",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=300"},
    )


@router.get("/metrics")
def metrics(session: Annotated[Session, Depends(get_session)]) -> dict[str, Any]:
    """Counts from the database only; LLM latency and cost come from the eval reports."""
    by_stage = dict(
        (stage.value, int(n))
        for stage, n in session.execute(
            select(Application.stage, func.count()).group_by(Application.stage)
        ).all()
    )
    by_approval = dict(
        (status.value, int(n))
        for status, n in session.execute(
            select(Approval.status, func.count()).group_by(Approval.status)
        ).all()
    )
    flagged = session.scalar(
        select(func.count()).select_from(Candidate).where(Candidate.injection_flag.is_(True))
    )
    # One score per application: the latest (HA-40 also saves the second scoring).
    latest = (
        select(Score.total)
        .ext(distinct_on(Score.application_id))
        .order_by(Score.application_id, Score.created_at.desc())
        .subquery()
    )
    avg_total = session.scalar(select(func.avg(latest.c.total)))
    checks = [
        BiasCheck.model_validate(b)
        for b in session.scalars(select(Score.bias_check).where(Score.bias_check.is_not(None)))
        if b
    ]
    rescored = [c.gap for b in checks for c in b.checks if not c.protected]
    edited = by_approval.get(ApprovalStatus.EDITED.value, 0)
    decided = sum(n for s, n in by_approval.items() if s != ApprovalStatus.PENDING.value)
    return {
        "applications": sum(by_stage.values()),
        "by_stage": by_stage,
        "approvals": by_approval,
        "injection_flagged": int(flagged or 0),
        "avg_score": round(float(avg_total), 2) if avg_total is not None else None,
        "bias": {
            "checked": len(checks),
            "protected": sum(all(c.protected for c in b.checks) for b in checks),
            "warnings": sum(any(c.warning for c in b.checks) for b in checks),
            "mean_gap": round(sum(rescored) / len(rescored), 3) if rescored else None,
        },
        "edit_rate": round(edited / decided, 3) if decided else None,
        "jobs": int(session.scalar(select(func.count()).select_from(Job)) or 0),
    }
