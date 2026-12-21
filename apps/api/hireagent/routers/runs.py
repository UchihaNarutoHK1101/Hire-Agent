"""Queue CVs for screening (HA-21)."""

import uuid
from pathlib import Path
from typing import Annotated

from arq import ArqRedis
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from hireagent.config import settings
from hireagent.db.models import Job
from hireagent.db.session import get_session
from hireagent.routers.deps import get_redis
from hireagent.worker import enqueue_batch

router = APIRouter(prefix="/jobs", tags=["runs"])


class RunRequest(BaseModel):
    files: list[str] = Field(min_length=1, description="File names inside CV_DIR")


class RunResponse(BaseModel):
    job_id: str
    queued: list[str]
    duplicates: int


def resolve_cv(name: str) -> str:
    base = Path(settings.cv_dir).resolve()
    path = (base / name).resolve()
    if not path.is_relative_to(base) or path.suffix.lower() != ".pdf" or not path.is_file():
        raise HTTPException(400, f"not a PDF inside CV_DIR: {name}")
    return str(path)


@router.post("/{job_id}/runs", response_model=RunResponse)
async def start_runs(
    job_id: uuid.UUID,
    body: RunRequest,
    session: Annotated[Session, Depends(get_session)],
    redis: Annotated[ArqRedis, Depends(get_redis)],
) -> RunResponse:
    if session.get(Job, job_id) is None:
        raise HTTPException(404, "job not found")
    paths = [resolve_cv(f) for f in body.files]
    queued = await enqueue_batch(redis, str(job_id), paths)
    return RunResponse(job_id=str(job_id), queued=queued, duplicates=len(paths) - len(queued))
