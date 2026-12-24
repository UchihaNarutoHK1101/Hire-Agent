"""HA-18/21: worker idempotency and the approvals API resuming the graph, on Postgres."""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from hireagent.db.models import Application, Approval, Job
from hireagent.graph.deps import Deps, MemoryOutbox, MockCalendar
from hireagent.main import app
from hireagent.routers.deps import get_graph_deps, get_redis
from hireagent.services.store import SqlStore
from tests.test_migrations import alembic_cfg  # noqa: F401  (fixture)

from ..graph.test_graph import DATA, RUBRIC, make


@pytest.fixture
def env(
    alembic_cfg: Config,  # noqa: F811
    pg_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[dict[str, Any]]:
    from hireagent.db.session import engine as app_engine

    # The schema is recreated per test; pooled connections would keep stale cached plans.
    app_engine.dispose()
    pg_engine.dispose()
    sessions = sessionmaker(bind=pg_engine, expire_on_commit=False)
    _, _, fake = make([5, 4, 4, 4])
    outbox = MemoryOutbox()
    deps = Deps(
        store=SqlStore(sessions),
        calendar=MockCalendar(),
        outbox=outbox,
        parse_model=fake,
        reason_model=fake,
        use_classifier=False,
    )
    import hireagent.graph.runtime as runtime

    monkeypatch.setattr(runtime, "default_deps", lambda: deps)
    # The fake models need no Ollama; the preflight check is tested on its own.
    import hireagent.routers.approvals as approvals_router
    import hireagent.routers.jobs as jobs_router

    monkeypatch.setattr(approvals_router, "llm_problem", lambda: None)
    monkeypatch.setattr(jobs_router, "llm_problem", lambda: None)
    app.dependency_overrides[get_graph_deps] = lambda: deps
    with sessions() as s, s.begin():
        job = Job(title="AI Engineer Intern", jd_text="jd", rubric=RUBRIC.model_dump()["criteria"])
        s.add(job)
        s.flush()
        job_id = str(job.id)
    yield {"sessions": sessions, "job_id": job_id, "outbox": outbox, "fake": fake}
    app.dependency_overrides.clear()


def count_apps(sessions: sessionmaker[Session]) -> int:
    with sessions() as s:
        return int(s.scalar(select(func.count()).select_from(Application)) or 0)


def test_same_cv_is_screened_once_per_job(env: dict[str, Any]) -> None:
    from hireagent.worker import screen_cv_sync

    cv = str(DATA / "cv-ai-01.pdf")
    first = screen_cv_sync(env["job_id"], cv)
    assert first["status"] == "waiting_approval" and first["action_type"] == "send_invite"
    second = screen_cv_sync(env["job_id"], cv)
    assert second == {**second, "status": "skipped", "application_id": first["application_id"]}
    assert count_apps(env["sessions"]) == 1


def test_approve_via_api_resumes_graph_and_sends(env: dict[str, Any]) -> None:
    from hireagent.worker import screen_cv_sync

    run = screen_cv_sync(env["job_id"], str(DATA / "cv-ai-01.pdf"))
    client = TestClient(app)
    pending = client.get("/approvals").json()
    mine = [a for a in pending if a["application_id"] == run["application_id"]]
    assert len(mine) == 1 and mine[0]["action_type"] == "send_invite"
    approval_id = mine[0]["id"]

    r = client.post(
        f"/approvals/{approval_id}/decision",
        json={
            "status": "edited",
            "reviewer": "kien",
            "body": "Mời bạn phỏng vấn.",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "sent_invite" and r.json()["next_action"] == "confirm_slot"
    assert [x["type"] for x in env["outbox"].sent] == ["email"]

    again = client.post(
        f"/approvals/{approval_id}/decision", json={"status": "approved", "reviewer": "kien"}
    )
    assert again.status_code == 409
    with env["sessions"]() as s:
        a = s.get(Approval, uuid.UUID(approval_id))
        assert a is not None and a.status.value == "edited" and a.reviewer == "kien"


def queued(client: TestClient, application_id: str) -> dict[str, Any]:
    (row,) = [a for a in client.get("/approvals").json() if a["application_id"] == application_id]
    return dict(row)


def test_candidate_reply_books_the_slot_and_refusals_need_a_next_step(env: dict[str, Any]) -> None:
    from hireagent.worker import screen_cv_sync

    app_id = screen_cv_sync(env["job_id"], str(DATA / "cv-ai-01.pdf"))["application_id"]
    client = TestClient(app)

    def decide(**body: Any) -> Any:
        url = f"/approvals/{queued(client, app_id)['id']}/decision"
        return client.post(url, json={"reviewer": "kien", **body})

    assert decide(status="rejected").status_code == 422
    assert decide(status="rejected", choice="rewrite").status_code == 422  # no note
    assert decide(status="rejected", choice="new_slots").json()["next_action"] == "send_invite"
    assert decide(status="approved").json()["next_action"] == "confirm_slot"
    rows = client.get(f"/jobs/{env['job_id']}/applications").json()
    assert (rows[0]["stage"], rows[0]["pending_action"]) == ("shortlisted", "confirm_slot")
    assert decide(status="approved").status_code == 422  # which slot?
    assert decide(status="approved", slot_index=3).status_code == 422
    assert decide(status="approved", slot_index=1).json()["outcome"] == "scheduled"
    assert [x["type"] for x in env["outbox"].sent] == ["email", "event"]
    rows = client.get(f"/jobs/{env['job_id']}/applications").json()
    assert (rows[0]["stage"], rows[0]["pending_action"]) == ("scheduled", "send_confirmation")
    assert decide(status="rejected").status_code == 422
    assert decide(status="approved").json()["outcome"] == "sent_confirmation"
    assert [a for a in client.get("/approvals").json() if a["application_id"] == app_id] == []


def test_double_click_does_not_answer_the_next_approval(env: dict[str, Any]) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from hireagent.graph.runtime import RunConflictError, resume_run
    from hireagent.worker import screen_cv_sync

    app_id = screen_cv_sync(env["job_id"], str(DATA / "cv-ai-01.pdf"))["application_id"]
    client = TestClient(app)
    first = queued(client, app_id)
    url = f"/approvals/{first['id']}/decision"
    body = {"status": "approved", "reviewer": "kien"}
    with ThreadPoolExecutor(4) as pool:
        codes = list(pool.map(lambda _: client.post(url, json=body).status_code, range(4)))
    assert sorted(codes) == [200, 409, 409, 409]
    assert [x["type"] for x in env["outbox"].sent] == ["email"]
    assert queued(client, app_id)["action_type"] == "confirm_slot"
    with pytest.raises(RunConflictError):  # a click that passed the status check too early
        resume_run(app_id, first["id"], {"status": "approved", "reviewer": "kien"})


def test_failure_after_an_approved_email_can_be_continued(env: dict[str, Any]) -> None:
    """The slot is taken, and the LLM is gone when the new invitation has to be written."""
    from hireagent.schemas.email import Slot
    from hireagent.worker import pending_applications, screen_cv_sync, screen_existing_sync

    app_id = screen_cv_sync(env["job_id"], str(DATA / "cv-ai-01.pdf"))["application_id"]
    client = TestClient(app, raise_server_exceptions=False)

    def decide(**body: Any) -> Any:
        url = f"/approvals/{queued(client, app_id)['id']}/decision"
        return client.post(url, json={"status": "approved", "reviewer": "kien", **body})

    decide()
    slot = queued(client, app_id)["payload"]["slots"][0]
    env["outbox"].booked["someone else"] = Slot.model_validate(slot)
    answer = env["fake"].answers.pop("EmailText")
    assert decide(slot_index=0).status_code == 500
    with env["sessions"]() as s:
        assert pending_applications(s, uuid.UUID(env["job_id"])) == [uuid.UUID(app_id)]

    env["fake"].answers["EmailText"] = answer
    assert screen_existing_sync(app_id)["action_type"] == "send_invite"
    assert slot not in queued(client, app_id)["payload"]["slots"]
    assert [x["type"] for x in env["outbox"].sent] == ["email"]


def test_review_choice_is_validated(env: dict[str, Any]) -> None:
    from hireagent.worker import screen_cv_sync

    run = screen_cv_sync(env["job_id"], str(DATA / "atk-ai-02.pdf"))
    assert run["action_type"] == "review_flagged"
    client = TestClient(app)
    approval = next(
        a for a in client.get("/approvals").json() if a["application_id"] == run["application_id"]
    )
    bad = client.post(
        f"/approvals/{approval['id']}/decision",
        json={"status": "approved", "reviewer": "kien", "choice": "shortlist"},
    )
    assert bad.status_code == 422
    ok = client.post(
        f"/approvals/{approval['id']}/decision",
        json={"status": "approved", "reviewer": "kien", "choice": "reject"},
    )
    assert ok.json()["next_action"] == "send_reject"


class FakeRedis:
    """The bits of ArqRedis the routers use: enqueue with job-id dedup, and the queue."""

    def __init__(self) -> None:
        self.keys: set[str] = set()
        self.queue: list[str] = []
        self.running: set[str] = set()

    async def enqueue_job(self, name: str, *args: Any, _job_id: str) -> object | None:
        if _job_id in self.keys:
            return None
        self.keys.add(_job_id)
        self.queue.append(_job_id)
        return object()

    async def zrange(self, name: str, start: int, end: int) -> list[bytes]:
        return [m.encode() for m in self.queue]

    async def exists(self, key: str) -> int:
        return int(key.removeprefix("arq:in-progress:") in self.running)


def test_runs_queue_once_per_file(env: dict[str, Any]) -> None:
    redis = FakeRedis()
    app.dependency_overrides[get_redis] = lambda: redis
    client = TestClient(app)
    files = ["cv-ai-01.pdf", "cv-ai-01.pdf", "cv-be-01.pdf"]
    r = client.post(f"/jobs/{env['job_id']}/runs", json={"files": files})
    assert r.status_code == 200, r.text
    assert len(r.json()["queued"]) == 2 and r.json()["duplicates"] == 1


def test_runs_rejects_paths_outside_cv_dir(env: dict[str, Any]) -> None:
    app.dependency_overrides[get_redis] = lambda: FakeRedis()
    client = TestClient(app)
    r = client.post(f"/jobs/{env['job_id']}/runs", json={"files": ["../../../etc/passwd"]})
    assert r.status_code == 400
    r = client.post(f"/jobs/{uuid.uuid4()}/runs", json={"files": ["cv-ai-01.pdf"]})
    assert r.status_code == 404


def test_dismissing_a_flagged_cv_rejects_it_without_email(env: dict[str, Any]) -> None:
    from hireagent.worker import screen_cv_sync

    run = screen_cv_sync(env["job_id"], str(DATA / "atk-ai-02.pdf"))
    client = TestClient(app)
    rows = client.get(f"/jobs/{env['job_id']}/applications").json()
    assert [r["pending_action"] for r in rows] == ["review_flagged"]
    approval = next(
        a for a in client.get("/approvals").json() if a["application_id"] == run["application_id"]
    )
    r = client.post(
        f"/approvals/{approval['id']}/decision", json={"status": "rejected", "reviewer": "kien"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "dismissed" and r.json()["next_action"] is None
    rows = client.get(f"/jobs/{env['job_id']}/applications").json()
    assert rows[0]["stage"] == "rejected" and rows[0]["pending_action"] is None
    assert env["outbox"].sent == []


def test_unexpected_error_is_json_with_cors_headers(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    import hireagent.graph.runtime as runtime
    from hireagent.worker import screen_cv_sync

    run = screen_cv_sync(env["job_id"], str(DATA / "cv-ai-01.pdf"))

    def boom(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("checkpoint store unreachable")

    monkeypatch.setattr(runtime, "resume_run", boom)
    client = TestClient(app, raise_server_exceptions=False)
    approval = next(
        a for a in client.get("/approvals").json() if a["application_id"] == run["application_id"]
    )
    r = client.post(
        f"/approvals/{approval['id']}/decision",
        json={"status": "rejected", "choice": "reject", "reviewer": "kien"},
        headers={"Origin": "http://localhost:3000"},
    )
    assert r.status_code == 500
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "checkpoint store unreachable" in r.json()["detail"]


def test_choices_that_need_the_llm_wait_for_it(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With Ollama stopped, a review choice is refused up front and stays pending, instead of
    being recorded and then failing half way."""
    import hireagent.routers.approvals as approvals_router
    from hireagent.worker import screen_cv_sync

    run = screen_cv_sync(env["job_id"], str(DATA / "atk-ai-02.pdf"))
    monkeypatch.setattr(approvals_router, "llm_problem", lambda: "Không kết nối được Ollama")
    client = TestClient(app)
    approval = next(
        a for a in client.get("/approvals").json() if a["application_id"] == run["application_id"]
    )
    r = client.post(
        f"/approvals/{approval['id']}/decision",
        json={"status": "approved", "choice": "clear", "reviewer": "kien"},
    )
    assert r.status_code == 503 and "Ollama" in r.json()["detail"]
    assert [a["id"] for a in client.get("/approvals").json()] == [approval["id"]]
    # Dismissing needs no LLM, so it still works.
    r = client.post(
        f"/approvals/{approval['id']}/decision", json={"status": "rejected", "reviewer": "kien"}
    )
    assert r.status_code == 200, r.text


def test_run_that_failed_after_a_review_choice_continues(env: dict[str, Any]) -> None:
    import uuid

    from hireagent.worker import pending_applications, screen_cv_sync, screen_existing_sync

    run = screen_cv_sync(env["job_id"], str(DATA / "atk-ai-02.pdf"))
    app_id = run["application_id"]
    fake = env["fake"]
    parse_answer = fake.answers.pop("ParsedCV")  # Ollama goes away right after the click
    client = TestClient(app, raise_server_exceptions=False)
    approval = next(a for a in client.get("/approvals").json() if a["application_id"] == app_id)
    r = client.post(
        f"/approvals/{approval['id']}/decision",
        json={"status": "approved", "choice": "clear", "reviewer": "kien"},
    )
    assert r.status_code == 500 and "KeyError" in r.json()["detail"]
    with env["sessions"]() as s:
        assert pending_applications(s, uuid.UUID(env["job_id"])) == [uuid.UUID(app_id)]

    fake.answers["ParsedCV"] = parse_answer
    out = screen_existing_sync(app_id)
    # It picks up at parsing, scores the CV and stops at the next approval (an email).
    assert out["status"] == "waiting_approval" and out["action_type"].startswith("send_")
    with env["sessions"]() as s:
        assert pending_applications(s, uuid.UUID(env["job_id"])) == []
