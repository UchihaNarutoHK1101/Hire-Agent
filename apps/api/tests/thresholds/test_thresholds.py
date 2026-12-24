"""HA-38: a shortlist threshold per job, chosen from the recruiter's labels."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from hireagent.db.models import Application, AuditLog, Candidate, Score
from hireagent.main import app
from hireagent.services.thresholds import LEVELS, ScoredCV, best_level
from tests.test_migrations import alembic_cfg  # noqa: F401  (fixture)

from ..api.test_runs_and_approvals import env  # noqa: F401  (fixture)
from ..graph.test_graph import DATA, RUBRIC


def cv(total: float, label: bool, weak_must: bool = False) -> ScoredCV:
    return ScoredCV(
        application_id="a", name=None, file=None, total=total, weak_must=weak_must, label=label
    )


@pytest.mark.parametrize(
    ("cvs", "expected"),
    [
        # 3.5 already separates them: nothing to change.
        ([cv(4.0, True), cv(3.0, False)], 3.5),
        # Every level in 2.6-3.0 fits: the middle, not the edge at a CV's own score.
        ([cv(3.0, True), cv(3.4, True), cv(2.5, False)], 2.8),
        ([cv(4.4, True), cv(3.9, False), cv(3.6, False)], 4.2),
        # A weak must-have never passes, so it cannot pull the level down.
        ([cv(4.0, True), cv(2.2, True, weak_must=True), cv(3.0, False)], 3.5),
    ],
)
def test_best_level(cvs: list[ScoredCV], expected: float) -> None:
    assert best_level(cvs) == expected


def test_levels_are_the_steps_of_the_plan() -> None:
    assert LEVELS[0] == 2.0 and LEVELS[-1] == 4.5 and len(LEVELS) == 26 and 3.3 in LEVELS


def add(env: dict[str, Any], score: int, names: list[str] | None = None, **cand: Any) -> str:  # noqa: F811
    """A CV with the same score on every criterion, so its total is that score."""
    item = {"score": score, "evidence": ["x"], "reasoning": "", "evidence_valid": True}
    with env["sessions"]() as s, s.begin():
        c = Candidate(**cand)
        s.add(c)
        s.flush()
        a = Application(job_id=uuid.UUID(env["job_id"]), candidate_id=c.id)
        s.add(a)
        s.flush()
        s.add(
            Score(
                application_id=a.id,
                total=score,
                per_criterion={n: item for n in names or [c.name for c in RUBRIC.criteria]},
                model="fake",
                prompt_version="matcher.v3",
            )
        )
        return str(a.id)


def test_labels_set_the_level_for_cvs_scored_later(env: dict[str, Any]) -> None:  # noqa: F811
    from hireagent.worker import screen_cv_sync

    client = TestClient(app)
    url = f"/jobs/{env['job_id']}"
    ids = [add(env, n) for n in (5, 4, 3, 3, 2)]
    add(env, 5, injection_flag=True)
    add(env, 5, names=["Removed criterion"])

    def label(i: int, interview: bool | None) -> Any:
        body = {"interview": interview, "editor": "kien"}
        r = client.put(f"{url}/labels/{ids[i]}", json=body)
        assert r.status_code == 200, r.text
        return r.json()

    c = client.get(f"{url}/threshold").json()
    assert (c["threshold"], c["suggested"], len(c["cvs"]), c["outdated"]) == (3.5, None, 5, 1)

    for i in range(4):
        c = label(i, True)
    assert c["labelled"] == 4 and c["suggested"] is None
    assert label(4, True)["suggested"] is None  # five labels, all of one kind
    c = label(4, False)
    # 2.1 to 3.0 all fit.
    assert (c["suggested"], c["matched_suggested"], c["matched_default"]) == (2.6, 5, 3)
    # Without the only "no", every level up to 3.0 fits the rest: the middle, 2.5, rejects it too.
    assert c["matched_unseen"] == 5
    at = {x["threshold"]: (x["passed"], x["matched"]) for x in c["levels"]}
    assert at[2.0] == (5, 4) and at[3.5] == (2, 3)
    assert client.get(url).json()["shortlist_threshold"] == 3.5  # labels alone change nothing

    for bad in (1.9, 4.6):
        assert client.put(f"{url}/threshold", json={"value": bad}).status_code == 422
    c = client.put(f"{url}/threshold", json={"value": 4.5, "editor": "kien"}).json()
    assert c["threshold"] == 4.5 and c["matched_now"] == 2
    assert client.get(url).json()["shortlist_threshold"] == 4.5

    # The fake model gives 4.38: shortlisted at 3.5, for a person to decide at 4.5.
    out = screen_cv_sync(env["job_id"], str(DATA / "cv-ai-01.pdf"))
    assert out["action_type"] == "review_score"
    detail = client.get(f"/applications/{out['application_id']}").json()
    assert detail["score"]["shortlist_threshold"] == 4.5
    rows = {a["id"]: a for a in client.get(f"{url}/applications").json()}
    assert rows[ids[0]]["shortlist_threshold"] == 3.5  # scored before the change

    assert client.put(f"{url}/threshold", json={"value": None}).json()["threshold"] == 3.5
    with env["sessions"]() as s:
        rows_ = s.scalars(
            select(AuditLog).where(AuditLog.action == "calibrate_threshold").order_by(AuditLog.id)
        ).all()
        assert rows_[0].actor == "user:kien"
        assert rows_[0].output == {"from": 3.5, "to": 4.5, "suggested": 2.6, "labels": 5}
        assert (rows_[1].output["from"], rows_[1].output["to"]) == (4.5, 3.5)


def test_changed_weights_count(env: dict[str, Any]) -> None:  # noqa: F811
    client = TestClient(app)
    a = add(env, 4)
    with env["sessions"]() as s, s.begin():
        row = s.scalars(select(Score).where(Score.application_id == uuid.UUID(a))).one()
        row.per_criterion = {**row.per_criterion, "Git": {**row.per_criterion["Git"], "score": 0}}
    criteria = [c.model_dump() for c in RUBRIC.criteria]
    for c in criteria:
        c["weight"] = 7 if c["name"] == "Git" else 1
    client.put(f"/jobs/{env['job_id']}/rubric", json={"criteria": criteria})
    cvs = client.get(f"/jobs/{env['job_id']}/threshold").json()["cvs"]
    assert cvs[0]["total"] == pytest.approx(1.2)


def test_label_must_belong_to_the_job(env: dict[str, Any]) -> None:  # noqa: F811
    client = TestClient(app)
    a = add(env, 4)
    other = client.post("/jobs", json={"title": "B", "jd_text": "x"}).json()["id"]
    r = client.put(f"/jobs/{other}/labels/{a}", json={"interview": True})
    assert r.status_code == 404
    c = client.get(f"/jobs/{other}/threshold").json()  # no rubric yet
    assert c["cvs"] == [] and c["suggested"] is None
