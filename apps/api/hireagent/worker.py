"""ARQ worker: screen CVs in batches (HA-21).

Run: `uv run arq hireagent.worker.WorkerSettings`
Health: `uv run arq --check hireagent.worker.WorkerSettings` (used by docker compose).

Idempotency: the CV file's SHA-256 is the key. The ARQ job id is `screen:<job>:<hash>`, so
the same file queued twice for one job runs once, and a file already screened for that job
(an `extract_text` audit row with that hash) is skipped.
"""

import asyncio
import uuid
from pathlib import Path
from typing import Any, ClassVar

from arq import ArqRedis, func
from arq.connections import RedisSettings
from arq.constants import default_queue_name, in_progress_key_prefix
from sqlalchemy import select
from sqlalchemy.orm import Session

from hireagent.config import settings
from hireagent.db.models import (
    Application,
    ApplicationStage,
    Approval,
    ApprovalStatus,
    Candidate,
    Job,
)
from hireagent.db.session import SessionLocal
from hireagent.services.audit import file_sha256
from hireagent.services.store import find_application_by_hash


async def ping(ctx: dict[str, Any]) -> str:
    return "pong"


def create_application(job_id: uuid.UUID, cv_path: str) -> uuid.UUID:
    with SessionLocal() as s, s.begin():
        if s.get(Job, job_id) is None:
            raise LookupError(f"job {job_id} not found")
        cand = Candidate(raw_file_url=cv_path)
        s.add(cand)
        s.flush()
        app = Application(job_id=job_id, candidate_id=cand.id)
        s.add(app)
        s.flush()
        app.thread_id = str(app.id)
        return app.id


def screen_cv_sync(job_id: str, cv_path: str) -> dict[str, Any]:
    from hireagent.graph.runtime import start_run

    file_hash = file_sha256(cv_path)
    with SessionLocal() as s:
        existing = find_application_by_hash(s, file_hash, uuid.UUID(job_id))
    if existing is not None:
        return {"status": "skipped", "application_id": str(existing.id), "hash": file_hash}
    app_id = create_application(uuid.UUID(job_id), cv_path)
    out = start_run(app_id, cv_path)
    return {
        "status": "waiting_approval" if "__interrupt__" in out else "done",
        "application_id": str(app_id),
        "route": out.get("route"),
        "action_type": out.get("action_type"),
        "hash": file_hash,
    }


def candidate_file(raw_file_url: str | None) -> Path:
    """Where a stored CV lives in this container: as stored, or by file name in CV_DIR
    (seeded rows store paths like data/cvs/pdf/x.pdf, relative to the repo)."""
    if not raw_file_url:
        raise LookupError("candidate has no CV file")
    stored = Path(raw_file_url)
    for path in (stored, Path(settings.cv_dir) / stored.name):
        if path.is_file():
            return path.resolve()
    raise FileNotFoundError(raw_file_url)


# A run that finishes always stops at an approval. One that stopped on an error (LLM timeout,
# Ollama not running) is left in one of these stages and can be run again: either it never
# reached an approval, or a reviewer decided a review_* approval and the steps after it
# (parse, score, write the email) failed before the next approval. Runs past a send_*
# approval are never retried here: dispatch talks to the calendar and mail.
UNFINISHED = (ApplicationStage.NEW, ApplicationStage.PARSED, ApplicationStage.SCORED)


def _unfinished_filter() -> Any:
    approvals = select(Approval.id).where(Approval.application_id == Application.id)
    never_reached = ~approvals.exists()
    review_left_hanging = (
        approvals.where(
            Approval.action_type.in_(("review_flagged", "review_score")),
            Approval.status.in_((ApprovalStatus.APPROVED, ApprovalStatus.EDITED)),
        ).exists()
        & ~approvals.where(Approval.status == ApprovalStatus.PENDING).exists()
        & ~approvals.where(Approval.action_type.like("send_%")).exists()
    )
    return Application.stage.in_(UNFINISHED) & (never_reached | review_left_hanging)


def unfinished(session: Session, application_id: uuid.UUID) -> bool:
    found = session.scalar(
        select(Application.id).where(Application.id == application_id, _unfinished_filter())
    )
    return found is not None


def pending_applications(session: Session, job_id: uuid.UUID, limit: int = 50) -> list[uuid.UUID]:
    """Applications of the job that were never screened (e.g. seeded) or whose run stopped
    on an error."""
    rows = session.scalars(
        select(Application.id)
        .where(Application.job_id == job_id, _unfinished_filter())
        .order_by(Application.id)
    ).all()
    return list(rows[:limit])


def screen_existing_sync(application_id: str) -> dict[str, Any]:
    """Screen an application row that already exists, without creating a new one."""
    from hireagent.graph.runtime import start_run

    app_id = uuid.UUID(application_id)
    with SessionLocal() as s, s.begin():
        app = s.get(Application, app_id)
        if app is None:
            raise LookupError(f"application {application_id} not found")
        if not unfinished(s, app_id):
            return {"status": "skipped", "application_id": application_id}
        path = candidate_file(app.candidate.raw_file_url)
        app.thread_id = app.thread_id or str(app.id)
    out = start_run(app_id, str(path))
    return {
        "status": "waiting_approval" if "__interrupt__" in out else "done",
        "application_id": application_id,
        "route": out.get("route"),
        "action_type": out.get("action_type"),
    }


async def screen_existing(ctx: dict[str, Any], application_id: str) -> dict[str, Any]:
    return await asyncio.to_thread(screen_existing_sync, application_id)


def existing_job_id(application_id: uuid.UUID | str) -> str:
    return f"screen-app:{application_id}"


async def enqueue_existing(redis: ArqRedis, application_ids: list[uuid.UUID]) -> list[str]:
    """Queue screen_existing once per application; one already queued or running is skipped
    (same ARQ job id). The function keeps no result, so a failed run can be queued again."""
    queued: list[str] = []
    for app_id in application_ids:
        job = await redis.enqueue_job(
            "screen_existing", str(app_id), _job_id=existing_job_id(app_id)
        )
        if job is not None:
            queued.append(str(app_id))
    return queued


async def queued_for_job(
    redis: ArqRedis, job_id: str, application_ids: list[uuid.UUID]
) -> tuple[int, int, set[str]]:
    """(queued, running, application ids in the queue) for one job. ARQ keeps a job id in
    its queue until the job finishes, and marks running ones with an in-progress key."""
    mine = {existing_job_id(a): str(a) for a in application_ids}
    members = [
        m.decode() if isinstance(m, bytes) else str(m)
        for m in await redis.zrange(default_queue_name, 0, -1)
    ]
    ours = [m for m in members if m.startswith(f"screen:{job_id}:") or m in mine]
    running = 0
    for m in ours:
        if await redis.exists(in_progress_key_prefix + m):
            running += 1
    return len(ours), running, {mine[m] for m in ours if m in mine}


async def screen_cv(ctx: dict[str, Any], job_id: str, cv_path: str) -> dict[str, Any]:
    # The graph is synchronous (LLM calls, MCP client); run it off the event loop.
    return await asyncio.to_thread(screen_cv_sync, job_id, cv_path)


async def enqueue_batch(redis: ArqRedis, job_id: str, cv_paths: list[str]) -> list[str]:
    """Queue one screen_cv per file; duplicates (same job + same file hash) are dropped."""
    queued: list[str] = []
    for path in cv_paths:
        key = f"screen:{job_id}:{file_sha256(path)}"
        job = await redis.enqueue_job("screen_cv", job_id, str(Path(path)), _job_id=key)
        if job is not None:
            queued.append(key)
    return queued


class WorkerSettings:
    functions: ClassVar[list[Any]] = [
        ping,
        screen_cv,
        func(screen_existing, keep_result=0),
    ]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    # Write the health-check key often so `arq --check` works as a container healthcheck.
    health_check_interval = 10
    # Local models are slow on CPU: allow long jobs, few at a time. One Ollama on one GPU
    # answers one request at a time, so a second job only waits (and can hit the LLM timeout).
    job_timeout = 1800
    max_jobs = 1 if settings.llm_provider == "ollama" else 2
