"""CVs the reviewer corrected, used as examples when similar CVs are scored (HA-37).

A flagged CV is never an example, also when a reviewer cleared the flag: its text would sit in
the prompt of every similar candidate. Checked when saving and again when reading.
"""

import uuid

from sqlalchemy import Text, cast, func, select
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.orm import Session

from hireagent.db.models import Application, Candidate, ScoreExample
from hireagent.schemas.score import ReviewedExample


def save_example(
    session: Session, application_id: uuid.UUID, example: ReviewedExample, reviewer: str
) -> bool:
    """One example per application; a later correction replaces it."""
    app = session.get_one(Application, application_id)
    if app.candidate.injection_flag:
        return False
    values = {
        "cv_text": example.cv_text,
        "scores": example.scores,
        "verdict": example.verdict,
        "reason": example.reason,
        "reviewer": reviewer,
    }
    session.execute(
        insert(ScoreExample)
        .values(id=uuid.uuid4(), job_id=app.job_id, application_id=application_id, **values)
        .on_conflict_do_update(
            index_elements=[ScoreExample.application_id],
            set_={**values, "created_at": func.now()},
        )
    )
    return True


def similar_examples(
    session: Session, application_id: uuid.UUID, criteria: list[str], limit: int
) -> list[ReviewedExample]:
    """The most similar examples of the same job, nearest first. Empty when this CV has no
    embedding (model off). Only examples with a score for a criterion still in the rubric."""
    app = session.get_one(Application, application_id)
    vector = app.candidate.embedding
    if vector is None or limit <= 0:
        return []
    # Materialized: the HNSW index is approximate and filters afterwards, so it could miss
    # examples of a small job among many candidates. One job has few enough for an exact search.
    found = (
        select(ScoreExample.id, Candidate.embedding.cosine_distance(vector).label("distance"))
        .join(Application, Application.id == ScoreExample.application_id)
        .join(Candidate, Candidate.id == Application.candidate_id)
        .where(
            ScoreExample.job_id == app.job_id,
            ScoreExample.application_id != application_id,
            ScoreExample.scores.has_any(cast(criteria, ARRAY(Text))),
            Candidate.embedding.is_not(None),
            Candidate.injection_flag.is_(False),
        )
        .cte("found")
        .prefix_with("MATERIALIZED", dialect="postgresql")
    )
    rows = session.scalars(
        select(ScoreExample)
        .join(found, found.c.id == ScoreExample.id)
        .order_by(found.c.distance, ScoreExample.id)
        .limit(limit)
    ).all()
    return [
        ReviewedExample.model_validate(
            {
                "id": str(r.id),
                "cv_text": r.cv_text,
                "scores": r.scores,
                "verdict": r.verdict,
                "reason": r.reason,
            }
        )
        for r in rows
    ]
