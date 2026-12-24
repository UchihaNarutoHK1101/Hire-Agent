"""HA-20: the graph against Postgres: data rows and one audit row per step."""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from alembic.config import Config
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from hireagent.db.models import (
    Application,
    Approval,
    AuditLog,
    Candidate,
    EmailDraft,
    EmailStatus,
    Job,
    Score,
)
from hireagent.graph.build import build_graph
from hireagent.graph.deps import Deps, MemoryOutbox, MockCalendar
from hireagent.services.audit import file_sha256
from hireagent.services.store import SqlStore, find_application_by_hash
from tests.test_migrations import alembic_cfg  # noqa: F401  (fixture)

from .test_graph import DATA, RUBRIC, make, resume


@pytest.fixture
def sessions(alembic_cfg: Config, pg_engine: Engine) -> Iterator[sessionmaker[Session]]:  # noqa: F811
    yield sessionmaker(bind=pg_engine, expire_on_commit=False)


def seed(sessions: sessionmaker[Session]) -> str:
    with sessions() as s, s.begin():
        job = Job(title="AI Engineer Intern", jd_text="jd", rubric=RUBRIC.model_dump()["criteria"])
        cand = Candidate(raw_file_url=str(DATA / "cv-ai-01.pdf"))
        s.add_all([job, cand])
        s.flush()
        app = Application(job_id=job.id, candidate_id=cand.id, thread_id=str(uuid.uuid4()))
        s.add(app)
        s.flush()
        return str(app.id)


def test_graph_writes_rows_and_audit(sessions: sessionmaker[Session]) -> None:
    app_id = seed(sessions)
    _, mem_deps, fake = make([5, 4, 4, 4])
    deps = Deps(
        store=SqlStore(sessions),
        calendar=MockCalendar(),
        outbox=MemoryOutbox(),
        parse_model=fake,
        reason_model=fake,
        use_classifier=False,
    )
    graph = build_graph(deps, InMemorySaver())
    state: dict[str, Any] = {
        "application_id": app_id,
        "cv_path": str(DATA / "cv-ai-01.pdf"),
        "job_title": "AI Engineer Intern",
        "rubric": RUBRIC.model_dump(),
    }
    config = {"configurable": {"thread_id": app_id}}
    out = graph.invoke(state, config)  # type: ignore[arg-type]
    assert "__interrupt__" in out

    with sessions() as s:
        app = s.get(Application, uuid.UUID(app_id))
        assert app is not None and app.stage.value == "shortlisted"
        assert app.candidate.parsed and app.candidate.full_name == "Le Quang Huy"
        assert not app.candidate.injection_flag
        score = s.scalars(select(Score).where(Score.application_id == app.id)).one()
        assert score.prompt_version == "matcher.v4"
        draft = s.scalars(select(EmailDraft).where(EmailDraft.application_id == app.id)).one()
        assert draft.status == EmailStatus.DRAFT
        approval = s.scalars(select(Approval).where(Approval.application_id == app.id)).one()
        assert approval.status.value == "pending"

    resume(graph, app_id, {"status": "approved", "reviewer": "kien", "comment": "ok"})
    resume(graph, app_id, {"status": "approved", "reviewer": "kien", "slot_index": 0})
    resume(graph, app_id, {"status": "approved", "reviewer": "kien"})

    with sessions() as s:
        drafts = s.scalars(
            select(EmailDraft).where(EmailDraft.application_id == uuid.UUID(app_id))
        ).all()
        assert {d.kind.value for d in drafts} == {"invite", "follow_up"}
        assert {d.status for d in drafts} == {EmailStatus.APPROVED}
        approvals = s.scalars(
            select(Approval)
            .where(Approval.application_id == uuid.UUID(app_id))
            .order_by(Approval.decided_at)
        ).all()
        assert [a.action_type for a in approvals] == [
            "send_invite",
            "confirm_slot",
            "send_confirmation",
        ]
        for approval in approvals:
            assert approval.status.value == "approved" and approval.reviewer == "kien"
            assert approval.decided_at is not None
        app = s.get(Application, uuid.UUID(app_id))
        assert app is not None and app.stage.value == "scheduled"
        ids = {app_id, *(str(a.id) for a in approvals)}
        actions = s.scalars(
            select(AuditLog.action).where(AuditLog.entity_id.in_(ids)).order_by(AuditLog.id)
        ).all()
        assert actions == [
            "extract_text",
            "check_injection",
            "parse_cv",
            "anonymize",
            "index_cv",
            "score",
            "bias_check",
            "propose_slots",
            "suggest_questions",
            "draft_invite",
            "request_approval",
            "decision_approved",
            "send_email",
            "request_approval",
            "decision_approved",
            "create_event",
            "draft_confirmation",
            "request_approval",
            "decision_approved",
            "send_email",
        ]
        actors = set(s.scalars(select(AuditLog.actor).where(AuditLog.entity_id.in_(ids))).all())
        assert "user:kien" in actors
        found = find_application_by_hash(s, file_sha256(DATA / "cv-ai-01.pdf"))
        assert found is not None


def test_both_scorings_are_saved_and_the_first_is_the_score(
    sessions: sessionmaker[Session],
) -> None:
    from .test_recheck import BELOW, PASS, answer_in_turn, match_draft

    app_id = seed(sessions)
    _, _, fake = make(PASS)
    answer_in_turn(fake, [match_draft(PASS), match_draft(BELOW)])
    deps = Deps(
        store=SqlStore(sessions),
        calendar=MockCalendar(),
        outbox=MemoryOutbox(),
        parse_model=fake,
        reason_model=fake,
        use_classifier=False,
    )
    state: dict[str, Any] = {
        "application_id": app_id,
        "cv_path": str(DATA / "cv-ai-01.pdf"),
        "job_title": "AI Engineer Intern",
        "rubric": RUBRIC.model_dump(),
    }
    config = {"configurable": {"thread_id": app_id}}
    build_graph(deps, InMemorySaver()).invoke(state, config)  # type: ignore[arg-type]
    with sessions() as s:
        totals = s.scalars(select(Score.total).order_by(Score.created_at)).all()
        from hireagent.routers.applications import metrics

        assert metrics(s)["avg_score"] == pytest.approx(totals[1], abs=0.01)
    assert totals[0] == 3.0 and totals[1] > 3.6
