"""The total a CV needs to be shortlisted, chosen per job from the recruiter's labels (HA-38).

Totals are computed again from the criterion scores with the rubric the job has now, so changed
weights count. CVs scored with other criteria cannot be compared and are left out, and so are
CVs the Guard flagged.
"""

from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from hireagent.db.models import Application, Candidate, Job, Score
from hireagent.graph.nodes.matcher import Thresholds, total_and_weak_must
from hireagent.schemas.rubric import DEFAULT_SHORTLIST, Rubric
from hireagent.schemas.score import CriterionScore

MIN_LEVEL, MAX_LEVEL = 2.0, 4.5
LEVELS = [n / 10 for n in range(round(MIN_LEVEL * 10), round(MAX_LEVEL * 10) + 1)]
MIN_LABELS = 5


class ScoredCV(BaseModel):
    application_id: str
    name: str | None
    file: str | None
    total: float
    weak_must: bool  # a must-have under the minimum: not shortlisted at any level
    label: bool | None

    def passes(self, level: float) -> bool:
        return self.total >= level and not self.weak_must


class Level(BaseModel):
    threshold: float
    passed: int  # of all scored CVs
    matched: int  # of the labelled ones


class Calibration(BaseModel):
    threshold: float
    default: float = DEFAULT_SHORTLIST
    min_labels: int = MIN_LABELS
    suggested: float | None  # null until there are enough labels of both kinds
    labelled: int
    matched_now: int
    matched_default: int
    matched_suggested: int | None
    matched_unseen: int | None  # each label predicted by a level chosen without it
    levels: list[Level]
    cvs: list[ScoredCV]
    outdated: int  # scored with other criteria than the rubric has now


def matches(cvs: Sequence[ScoredCV], level: float) -> int:
    return sum(cv.passes(level) == cv.label for cv in cvs if cv.label is not None)


def best_level(cvs: Sequence[ScoredCV]) -> float:
    """The level that agrees with the most labels. Several levels usually tie: keep the default
    if it is one of them, else take the middle of the nearest run, away from the CVs that would
    be on the edge."""
    counts = {level: matches(cvs, level) for level in LEVELS}
    top = max(counts.values())
    if counts[DEFAULT_SHORTLIST] == top:
        return DEFAULT_SHORTLIST
    runs: list[list[float]] = [[]]
    for level in LEVELS:
        if counts[level] == top:
            runs[-1].append(level)
        elif runs[-1]:
            runs.append([])
    nearest = min((r for r in runs if r), key=lambda r: min(abs(x - DEFAULT_SHORTLIST) for x in r))
    return nearest[len(nearest) // 2]


def scored_cvs(session: Session, job: Job) -> tuple[list[ScoredCV], int]:
    """(CVs scored with the current criteria, number of CVs scored with other ones)."""
    if not job.rubric:
        return [], 0
    rubric = Rubric.model_validate({"criteria": job.rubric})
    names = {c.name for c in rubric.criteria}
    rows = session.execute(
        select(Application, Candidate, Score.per_criterion)
        .join(Candidate, Candidate.id == Application.candidate_id)
        .join(Score, Score.application_id == Application.id)
        .where(Application.job_id == job.id, Candidate.injection_flag.is_(False))
        .ext(distinct_on(Application.id))
        .order_by(Application.id, Score.created_at.desc())
    ).all()
    cvs: list[ScoredCV] = []
    outdated = 0
    for app, cand, per_criterion in rows:
        if set(per_criterion) != names:
            outdated += 1
            continue
        scores = [CriterionScore(criterion=n, **s) for n, s in per_criterion.items()]
        total, weak_must = total_and_weak_must(scores, rubric, Thresholds().must_have_min)
        cvs.append(
            ScoredCV(
                application_id=str(app.id),
                name=cand.full_name,
                file=Path(cand.raw_file_url).name if cand.raw_file_url else None,
                total=total,
                weak_must=weak_must,
                label=app.interview_label,
            )
        )
    # Not by score: the order should not tell the recruiter what to answer.
    return sorted(cvs, key=lambda c: (c.name or c.file or "", c.application_id)), outdated


def calibration(session: Session, job: Job) -> Calibration:
    cvs, outdated = scored_cvs(session, job)
    labelled = [c for c in cvs if c.label is not None]
    enough = len(labelled) >= MIN_LABELS and len({c.label for c in labelled}) == 2
    suggested = best_level(labelled) if enough else None
    unseen = None
    if enough:
        unseen = sum(
            cv.passes(best_level([c for c in labelled if c is not cv])) == cv.label
            for cv in labelled
        )
    threshold = job.shortlist_threshold or DEFAULT_SHORTLIST
    return Calibration(
        threshold=threshold,
        suggested=suggested,
        labelled=len(labelled),
        matched_now=matches(labelled, threshold),
        matched_default=matches(labelled, DEFAULT_SHORTLIST),
        matched_suggested=None if suggested is None else matches(labelled, suggested),
        matched_unseen=unseen,
        levels=[
            Level(threshold=x, passed=sum(c.passes(x) for c in cvs), matched=matches(labelled, x))
            for x in LEVELS
        ],
        cvs=cvs,
        outdated=outdated,
    )
