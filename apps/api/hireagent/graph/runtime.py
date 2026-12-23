"""Wire the graph for real use: Postgres store + checkpoints, MCP calendar and outbox."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from hireagent.config import settings
from hireagent.db.models import Application
from hireagent.db.session import SessionLocal
from hireagent.graph.build import build_graph, postgres_checkpointer
from hireagent.graph.deps import Deps
from hireagent.graph.state import Decision, ScreeningState
from hireagent.schemas.rubric import DEFAULT_SHORTLIST
from hireagent.services.embeddings import default_embedder
from hireagent.services.mcp_client import McpCalendar, McpOutbox
from hireagent.services.store import SqlStore


def default_deps() -> Deps:
    return Deps(
        check_bias=settings.bias_check,
        example_count=settings.matcher_examples,
        recheck=settings.score_recheck,
        store=SqlStore(SessionLocal),
        calendar=McpCalendar(),
        outbox=McpOutbox(),
        embedder=default_embedder(),
    )


@contextmanager
def open_graph(
    deps: Deps | None = None,
) -> Iterator[CompiledStateGraph[ScreeningState, None, ScreeningState, ScreeningState]]:
    with postgres_checkpointer() as saver:
        yield build_graph(deps or default_deps(), saver)


def initial_state(app: Application, cv_path: str) -> ScreeningState:
    return {
        "application_id": str(app.id),
        "cv_path": cv_path,
        "job_title": app.job.title,
        "rubric": {"criteria": app.job.rubric},
        "shortlist_threshold": app.job.shortlist_threshold or DEFAULT_SHORTLIST,
        "candidate_email": app.candidate.email,
        "language": "vi",
    }


def thread_config(thread_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": thread_id}}


def start_run(app_id: uuid.UUID, cv_path: str, deps: Deps | None = None) -> dict[str, Any]:
    with SessionLocal() as s:
        app = s.get(Application, app_id)
        if app is None:
            raise LookupError(app_id)
        state = initial_state(app, cv_path)
        thread_id = app.thread_id or str(app.id)
    config = thread_config(thread_id)
    with open_graph(deps) as graph:
        snapshot = graph.get_state(config)
        if snapshot.next and not snapshot.interrupts:
            # An earlier run on this thread stopped on an error: carry on from the node that
            # failed instead of extracting and guarding the CV again.
            return dict(graph.invoke(None, config))
        return dict(graph.invoke(state, config))


def resume_run(thread_id: str, decision: Decision, deps: Deps | None = None) -> dict[str, Any]:
    with open_graph(deps) as graph:
        return dict(graph.invoke(Command(resume=decision), thread_config(thread_id)))
