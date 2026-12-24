"""Jobs, rubric editing and CV upload for the dashboard (HA-27, HA-28)."""

import asyncio
import hashlib
import uuid
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

from arq import ArqRedis
from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hireagent.config import settings
from hireagent.db.models import (
    Application,
    ApplicationStage,
    Approval,
    ApprovalStatus,
    Candidate,
    Job,
    JobStatus,
    Score,
)
from hireagent.db.session import get_session
from hireagent.llm.health import llm_problem
from hireagent.routers.deps import get_redis
from hireagent.schemas.rubric import DEFAULT_SHORTLIST, Criterion, Rubric
from hireagent.services.audit import write_audit
from hireagent.services.thresholds import MAX_LEVEL, MIN_LEVEL, Calibration, calibration
from hireagent.worker import (
    enqueue_batch,
    enqueue_existing,
    pending_applications,
    queued_for_job,
)

router = APIRouter(prefix="/jobs", tags=["jobs"])


class JobIn(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    jd_text: str = Field(min_length=1)


class JobOut(BaseModel):
    id: str
    title: str
    jd_text: str
    status: str
    rubric: list[dict[str, Any]]
    shortlist_threshold: float
    created_at: datetime
    counts: dict[str, int]


class RubricIn(BaseModel):
    criteria: list[Criterion]
    editor: str = "user"


class ApplicationRow(BaseModel):
    id: str
    candidate_id: str
    name: str | None
    file: str | None
    stage: str
    total: float | None
    shortlist_threshold: float | None
    injection_flag: bool
    pending_action: str | None = Field(
        default=None, description="action_type of the approval waiting for a reviewer, if any"
    )


class UploadOut(BaseModel):
    job_id: str
    queued: list[str]
    duplicates: int
    files: list[str]


def _counts(session: Session, job_id: uuid.UUID) -> dict[str, int]:
    rows = session.execute(
        select(Application.stage, func.count())
        .where(Application.job_id == job_id)
        .group_by(Application.stage)
    ).all()
    return {stage.value: int(n) for stage, n in rows}


def _out(session: Session, job: Job) -> JobOut:
    return JobOut(
        id=str(job.id),
        title=job.title,
        jd_text=job.jd_text,
        status=job.status.value,
        rubric=list(job.rubric or []),
        shortlist_threshold=job.shortlist_threshold or DEFAULT_SHORTLIST,
        created_at=job.created_at,
        counts=_counts(session, job.id),
    )


def _job(session: Session, job_id: uuid.UUID) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    return job


@router.get("", response_model=list[JobOut])
def list_jobs(session: Annotated[Session, Depends(get_session)]) -> list[JobOut]:
    jobs = session.scalars(select(Job).order_by(Job.created_at.desc()).limit(200)).all()
    return [_out(session, j) for j in jobs]


@router.post("", response_model=JobOut, status_code=201)
def create_job(body: JobIn, session: Annotated[Session, Depends(get_session)]) -> JobOut:
    with session.begin():
        job = Job(title=body.title, jd_text=body.jd_text, status=JobStatus.OPEN)
        session.add(job)
        session.flush()
        write_audit(
            session,
            actor="user",
            action="create_job",
            entity="job",
            entity_id=str(job.id),
            output={"title": body.title},
        )
    return _out(session, job)


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: uuid.UUID, session: Annotated[Session, Depends(get_session)]) -> JobOut:
    return _out(session, _job(session, job_id))


@router.put("/{job_id}/rubric", response_model=JobOut)
def put_rubric(
    job_id: uuid.UUID, body: RubricIn, session: Annotated[Session, Depends(get_session)]
) -> JobOut:
    try:
        rubric = Rubric(criteria=body.criteria)
    except ValidationError as exc:
        raise HTTPException(422, [e["msg"] for e in exc.errors()]) from exc
    with session.begin():
        job = _job(session, job_id)
        job.rubric = rubric.model_dump()["criteria"]
        write_audit(
            session,
            actor=f"user:{body.editor}",
            action="edit_rubric",
            entity="job",
            entity_id=str(job_id),
            output={"criteria": [c.name for c in rubric.criteria]},
        )
    return _out(session, job)


@router.post("/{job_id}/rubric/generate", response_model=JobOut)
def generate(job_id: uuid.UUID, session: Annotated[Session, Depends(get_session)]) -> JobOut:
    """Ask the LLM for a rubric draft and save it. Slow on a local model (a minute or more)."""
    from hireagent.services.rubric import generate_rubric

    job = _job(session, job_id)
    rubric, prompt_id = generate_rubric(job.jd_text)
    with session.begin():
        job = _job(session, job_id)
        job.rubric = rubric.model_dump()["criteria"]
        write_audit(
            session,
            actor="agent:rubric",
            action="generate_rubric",
            entity="job",
            entity_id=str(job_id),
            output={"prompt": prompt_id, "criteria": [c.name for c in rubric.criteria]},
        )
    return _out(session, job)


class LabelIn(BaseModel):
    interview: bool | None = Field(description="Worth an interview; null removes the label")
    editor: str = "user"


class ThresholdIn(BaseModel):
    value: float | None = Field(ge=MIN_LEVEL, le=MAX_LEVEL, description="null: the default")
    editor: str = "user"


@router.get("/{job_id}/threshold", response_model=Calibration)
def get_threshold(
    job_id: uuid.UUID, session: Annotated[Session, Depends(get_session)]
) -> Calibration:
    return calibration(session, _job(session, job_id))


@router.put("/{job_id}/labels/{application_id}", response_model=Calibration)
def put_label(
    job_id: uuid.UUID,
    application_id: uuid.UUID,
    body: LabelIn,
    session: Annotated[Session, Depends(get_session)],
) -> Calibration:
    """Only a label: the threshold changes when the recruiter saves one."""
    with session.begin():
        job = _job(session, job_id)
        app = session.get(Application, application_id)
        if app is None or app.job_id != job_id:
            raise HTTPException(404, "application not found")
        app.interview_label = body.interview
        write_audit(
            session,
            actor=f"user:{body.editor}",
            action="label_interview",
            entity="application",
            entity_id=str(application_id),
            output={"interview": body.interview},
        )
        session.flush()
        return calibration(session, job)


@router.put("/{job_id}/threshold", response_model=Calibration)
def put_threshold(
    job_id: uuid.UUID, body: ThresholdIn, session: Annotated[Session, Depends(get_session)]
) -> Calibration:
    """For CVs scored from now on; earlier scores keep the conclusion they were given."""
    with session.begin():
        job = _job(session, job_id)
        before = calibration(session, job)
        job.shortlist_threshold = body.value
        write_audit(
            session,
            actor=f"user:{body.editor}",
            action="calibrate_threshold",
            entity="job",
            entity_id=str(job_id),
            output={
                "from": before.threshold,
                "to": body.value or DEFAULT_SHORTLIST,
                "suggested": before.suggested,
                "labels": before.labelled,
            },
        )
        session.flush()
        return calibration(session, job)


@router.get("/{job_id}/applications", response_model=list[ApplicationRow])
def list_applications(
    job_id: uuid.UUID, session: Annotated[Session, Depends(get_session)]
) -> list[ApplicationRow]:
    _job(session, job_id)
    latest = (
        select(Score.application_id, func.max(Score.created_at).label("ts"))
        .group_by(Score.application_id)
        .subquery()
    )
    rows = session.execute(
        select(Application, Candidate, Score.total, Score.shortlist_threshold)
        .join(Candidate, Candidate.id == Application.candidate_id)
        .outerjoin(latest, latest.c.application_id == Application.id)
        .outerjoin(
            Score,
            (Score.application_id == Application.id) & (Score.created_at == latest.c.ts),
        )
        .where(Application.job_id == job_id)
        .limit(1000)
    ).all()
    pending: dict[uuid.UUID, str] = {
        app_id: action
        for app_id, action in session.execute(
            select(Approval.application_id, Approval.action_type)
            .join(Application, Application.id == Approval.application_id)
            .where(Application.job_id == job_id, Approval.status == ApprovalStatus.PENDING)
        ).all()
    }
    return [
        ApplicationRow(
            id=str(app.id),
            candidate_id=str(cand.id),
            name=cand.full_name,
            file=Path(cand.raw_file_url).name if cand.raw_file_url else None,
            stage=app.stage.value,
            total=total,
            shortlist_threshold=threshold,
            injection_flag=cand.injection_flag,
            pending_action=pending.get(app.id),
        )
        for app, cand, total, threshold in rows
    ]


def _save_upload(data: bytes) -> Path:
    if not data.startswith(b"%PDF-"):
        raise HTTPException(400, "file is not a PDF")
    if len(data) > settings.upload_max_mb * 1024 * 1024:
        raise HTTPException(413, f"file larger than {settings.upload_max_mb} MB")
    folder = Path(settings.upload_dir).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    # Named by content hash: the client's file name never touches the file system.
    path = folder / f"{hashlib.sha256(data).hexdigest()}.pdf"
    if not path.exists():
        path.write_bytes(data)
    return path


@router.post("/{job_id}/upload", response_model=UploadOut)
async def upload_cvs(
    job_id: uuid.UUID,
    files: list[UploadFile],
    session: Annotated[Session, Depends(get_session)],
    redis: Annotated[ArqRedis, Depends(get_redis)],
) -> UploadOut:
    job = _job(session, job_id)
    if not job.rubric:
        raise HTTPException(409, "job has no rubric yet")
    if not files:
        raise HTTPException(400, "no files")
    problem = await asyncio.to_thread(llm_problem)
    if problem:
        raise HTTPException(503, problem)
    paths = [str(_save_upload(await f.read())) for f in files[:50]]
    queued = await enqueue_batch(redis, str(job_id), paths)
    return UploadOut(
        job_id=str(job_id),
        queued=queued,
        duplicates=len(paths) - len(queued),
        files=[Path(p).name for p in paths],
    )


class PendingOut(BaseModel):
    job_id: str
    pending: int
    queued: int


@router.post("/{job_id}/screen-pending", response_model=PendingOut)
async def screen_pending(
    job_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
    redis: Annotated[ArqRedis, Depends(get_redis)],
) -> PendingOut:
    """Queue the job's applications that exist but were never screened (e.g. seeded)."""
    job = _job(session, job_id)
    if not job.rubric:
        raise HTTPException(409, "job has no rubric yet")
    problem = await asyncio.to_thread(llm_problem)
    if problem:
        raise HTTPException(503, problem)
    ids = pending_applications(session, job_id)
    queued = await enqueue_existing(redis, ids)
    return PendingOut(job_id=str(job_id), pending=len(ids), queued=len(queued))


class QueueOut(BaseModel):
    job_id: str
    waiting: int = Field(description="Unfinished applications that are not in the queue")
    queued: int = Field(description="Screening jobs in the queue, running ones included")
    running: int
    queued_ids: list[str]
    waiting_ids: list[str]


@router.get("/{job_id}/queue", response_model=QueueOut)
async def screening_queue(
    job_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
    redis: Annotated[ArqRedis, Depends(get_redis)],
) -> QueueOut:
    """What the worker still has to do for this job, for the pipeline page to show."""
    _job(session, job_id)
    ids = pending_applications(session, job_id, limit=10_000)
    queued, running, queued_ids = await queued_for_job(redis, str(job_id), ids)
    return QueueOut(
        job_id=str(job_id),
        waiting=len([a for a in ids if str(a) not in queued_ids]),
        queued=queued,
        running=running,
        queued_ids=sorted(queued_ids),
        waiting_ids=sorted(str(a) for a in ids if str(a) not in queued_ids),
    )


__all__ = ["ApplicationStage", "router"]
