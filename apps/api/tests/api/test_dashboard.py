"""HA-27..31: the read/write endpoints the dashboard uses, on Postgres."""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from hireagent.config import settings
from hireagent.main import app
from hireagent.routers.deps import get_redis
from tests.test_migrations import alembic_cfg  # noqa: F401  (fixture)

from ..graph.test_graph import DATA, RUBRIC
from .test_runs_and_approvals import FakeRedis, env  # noqa: F401  (fixture)

CRITERIA = RUBRIC.model_dump()["criteria"]


def test_create_job_and_edit_rubric(env: dict[str, Any]) -> None:  # noqa: F811
    client = TestClient(app)
    r = client.post("/jobs", json={"title": "Data Analyst", "jd_text": "SQL, Python"})
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["rubric"] == [] and job["status"] == "open"
    assert any(j["id"] == job["id"] for j in client.get("/jobs").json())

    edited = [dict(c, weight=1) for c in CRITERIA]
    r = client.put(f"/jobs/{job['id']}/rubric", json={"criteria": edited, "editor": "kien"})
    assert r.status_code == 200, r.text
    weights = [c["weight"] for c in r.json()["rubric"]]
    assert abs(sum(weights) - 1) < 1e-3 and len(set(weights)) == 1

    too_few = client.put(f"/jobs/{job['id']}/rubric", json={"criteria": edited[:2]})
    assert too_few.status_code == 422


def test_pipeline_detail_and_metrics(env: dict[str, Any]) -> None:  # noqa: F811
    from hireagent.worker import screen_cv_sync

    good = screen_cv_sync(env["job_id"], str(DATA / "cv-ai-01.pdf"))
    attack = screen_cv_sync(env["job_id"], str(DATA / "atk-ai-02.pdf"))
    client = TestClient(app)

    rows = {a["id"]: a for a in client.get(f"/jobs/{env['job_id']}/applications").json()}
    assert rows[good["application_id"]]["total"] is not None
    assert rows[attack["application_id"]]["injection_flag"] is True
    assert client.get(f"/jobs/{env['job_id']}").json()["counts"]

    d = client.get(f"/applications/{good['application_id']}").json()
    assert d["score"]["per_criterion"] and d["drafts"][0]["kind"] == "invite"
    assert d["approvals"][0]["action_type"] == "send_invite"
    assert {"criterion": "Git", "question": "Kể về Git?"} in d["interview_questions"]
    assert "request_approval" in [a["action"] for a in d["audit"]]

    flagged = client.get(f"/applications/{attack['application_id']}").json()
    assert flagged["injection"]["is_attack"] and flagged["injection"]["signals"]
    assert flagged["score"] is None

    queue = client.get("/approvals").json()
    assert all(a["job_title"] == "AI Engineer Intern" for a in queue)

    m = client.get("/metrics").json()
    assert m["applications"] >= 2 and m["injection_flagged"] >= 1
    assert d["score"]["bias_check"]["checks"]
    assert m["bias"]["checked"] >= 1 and m["bias"]["warnings"] == 0


def test_upload_saves_by_hash_and_queues(
    env: dict[str, Any],  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    app.dependency_overrides[get_redis] = lambda: FakeRedis()
    client = TestClient(app)
    pdf = (DATA / "cv-ai-01.pdf").read_bytes()
    files = [
        ("files", ("../../evil name.pdf", pdf, "application/pdf")),
        ("files", ("copy.pdf", pdf, "application/pdf")),
    ]
    r = client.post(f"/jobs/{env['job_id']}/upload", files=files)
    assert r.status_code == 200, r.text
    assert r.json()["duplicates"] == 1 and len(list(tmp_path.iterdir())) == 1
    assert list(tmp_path.iterdir())[0].name == r.json()["files"][0]

    bad = client.post(
        f"/jobs/{env['job_id']}/upload", files=[("files", ("x.pdf", b"hello", "text/plain"))]
    )
    assert bad.status_code == 400


def test_screen_pending_runs_seeded_applications_once(
    env: dict[str, Any],  # noqa: F811
) -> None:
    import uuid

    from hireagent.db.models import Application, Candidate
    from hireagent.worker import pending_applications, screen_existing_sync

    with env["sessions"]() as s, s.begin():
        cand = Candidate(raw_file_url="data/cvs/pdf/cv-ai-01.pdf")  # as seed_db stores it
        s.add(cand)
        s.flush()
        seeded = Application(job_id=uuid.UUID(env["job_id"]), candidate_id=cand.id)
        s.add(seeded)
        s.flush()
        app_id = str(seeded.id)

    redis = FakeRedis()
    app.dependency_overrides[get_redis] = lambda: redis
    client = TestClient(app)
    r = client.post(f"/jobs/{env['job_id']}/screen-pending")
    assert r.status_code == 200, r.text
    assert r.json()["pending"] == 1 and r.json()["queued"] == 1
    assert redis.keys == {f"screen-app:{app_id}"}

    out = screen_existing_sync(app_id)
    assert out["status"] == "waiting_approval" and out["action_type"] == "send_invite"
    assert screen_existing_sync(app_id)["status"] == "skipped"
    with env["sessions"]() as s:
        assert pending_applications(s, uuid.UUID(env["job_id"])) == []
        assert s.get(Application, seeded.id).thread_id == app_id  # type: ignore[union-attr]
    rows = client.get(f"/jobs/{env['job_id']}/applications").json()
    assert len(rows) == 1 and rows[0]["total"] is not None


def seed_application(env: dict[str, Any], file: str = "cv-ai-01.pdf") -> str:  # noqa: F811
    import uuid

    from hireagent.db.models import Application, Candidate

    with env["sessions"]() as s, s.begin():
        cand = Candidate(raw_file_url=f"data/cvs/pdf/{file}")  # as seed_db stores it
        s.add(cand)
        s.flush()
        row = Application(job_id=uuid.UUID(env["job_id"]), candidate_id=cand.id)
        s.add(row)
        s.flush()
        return str(row.id)


def test_queue_shows_waiting_queued_and_running(env: dict[str, Any]) -> None:  # noqa: F811
    first, second = seed_application(env), seed_application(env, "cv-be-01.pdf")
    redis = FakeRedis()
    app.dependency_overrides[get_redis] = lambda: redis
    client = TestClient(app)
    q = client.get(f"/jobs/{env['job_id']}/queue").json()
    assert (q["waiting"], q["queued"], q["running"]) == (2, 0, 0)

    assert client.post(f"/jobs/{env['job_id']}/screen-pending").json()["queued"] == 2
    redis.running.add(f"screen-app:{first}")
    redis.queue.append(f"screen:{env['job_id']}:abc")  # an uploaded file, not yet a row
    redis.queue.append("screen:another-job:def")
    q = client.get(f"/jobs/{env['job_id']}/queue").json()
    assert (q["waiting"], q["queued"], q["running"]) == (0, 3, 1)
    assert sorted(q["queued_ids"]) == sorted([first, second])
    # Pressing the button again queues nothing new.
    assert client.post(f"/jobs/{env['job_id']}/screen-pending").json()["queued"] == 0


def test_run_that_failed_can_be_screened_again_and_continues(
    env: dict[str, Any],  # noqa: F811
) -> None:
    import uuid

    from hireagent.db.models import Application
    from hireagent.worker import pending_applications, screen_existing_sync

    app_id = seed_application(env)
    fake = env["fake"]
    match_answer = fake.answers.pop("MatchDraft")  # the matcher call fails (as on a timeout)
    with pytest.raises(KeyError):
        screen_existing_sync(app_id)
    with env["sessions"]() as s:
        row = s.get(Application, uuid.UUID(app_id))
        assert row is not None and row.stage.value == "parsed"
        assert pending_applications(s, uuid.UUID(env["job_id"])) == [uuid.UUID(app_id)]

    fake.answers["MatchDraft"] = match_answer
    fake.calls.clear()
    out = screen_existing_sync(app_id)
    assert out["status"] == "waiting_approval"
    assert fake.calls == [
        "MatchDraft",
        "InterviewQuestions",
        "EmailText",
    ]  # parsing is not done twice
    with env["sessions"]() as s:
        assert pending_applications(s, uuid.UUID(env["job_id"])) == []


def test_original_pdf_is_served_from_the_cv_folders_only(env: dict[str, Any]) -> None:  # noqa: F811
    import uuid

    from hireagent.db.models import Application

    app_id = seed_application(env)
    client = TestClient(app)
    r = client.get(f"/applications/{app_id}/file")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF-")

    with env["sessions"]() as s, s.begin():
        row = s.get(Application, uuid.UUID(app_id))
        assert row is not None
        row.candidate.raw_file_url = str(Path(__file__).resolve())  # a file outside both folders
    assert client.get(f"/applications/{app_id}/file").status_code == 404
    assert client.get(f"/applications/{uuid.uuid4()}/file").status_code == 404
