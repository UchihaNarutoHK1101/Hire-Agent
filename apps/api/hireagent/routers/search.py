"""Search candidates by the content of their CV."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hireagent.db.models import Application, Candidate, CandidateChunk
from hireagent.db.session import get_session
from hireagent.services.embeddings import Embedder, default_embedder
from hireagent.services.search import Mode, search

router = APIRouter(tags=["search"])


class PassageOut(BaseModel):
    text: str
    similarity: float | None


class ApplicationRef(BaseModel):
    id: str
    job_id: str
    job_title: str
    stage: str


class HitOut(BaseModel):
    candidate_id: str
    name: str | None
    passages: list[PassageOut]
    applications: list[ApplicationRef]


class SearchOut(BaseModel):
    mode: Mode
    problem: str | None
    indexed: int
    hits: list[HitOut]


def get_embedder() -> Embedder | None:
    return default_embedder()


@router.get("/search", response_model=SearchOut)
def search_candidates(
    session: Annotated[Session, Depends(get_session)],
    embedder: Annotated[Embedder | None, Depends(get_embedder)],
    q: Annotated[str, Query(max_length=300)],
    job_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
) -> SearchOut:
    if not q.strip():
        raise HTTPException(422, "q is empty")
    result = search(session, q.strip(), embedder, job_id=job_id, limit=limit)
    ids = [h.candidate_id for h in result.hits]
    names = {
        i: name
        for i, name in session.execute(
            select(Candidate.id, Candidate.full_name).where(Candidate.id.in_(ids))
        ).all()
    }
    refs: dict[uuid.UUID, list[ApplicationRef]] = {}
    q_apps = select(Application).where(Application.candidate_id.in_(ids))
    if job_id is not None:
        q_apps = q_apps.where(Application.job_id == job_id)
    for app in session.scalars(q_apps):
        refs.setdefault(app.candidate_id, []).append(
            ApplicationRef(
                id=str(app.id),
                job_id=str(app.job_id),
                job_title=app.job.title,
                stage=app.stage.value,
            )
        )
    indexed = session.scalar(select(func.count(func.distinct(CandidateChunk.candidate_id))))
    return SearchOut(
        mode=result.mode,
        problem=result.problem,
        indexed=int(indexed or 0),
        hits=[
            HitOut(
                candidate_id=str(h.candidate_id),
                name=names.get(h.candidate_id),
                passages=[PassageOut(text=p.text, similarity=p.similarity) for p in h.passages],
                applications=refs.get(h.candidate_id, []),
            )
            for h in result.hits
        ],
    )
