"""Build the screening StateGraph (HA-17) with a PostgresSaver checkpointer.

    extract -> guard --flagged-----------------------------------------> prepare_approval
                     \\-> parse -> anonymize -> index -> match
    match --shortlist-> scheduler -> questions -> writer_invite -> prepare_approval
          \\--reject---> writer_reject ------------> prepare_approval
          \\--review-------------------------------> prepare_approval
    prepare_approval -> approval (interrupt) -> dispatch | back to parse/scheduler/writer | END

No email is sent and no event is created before a person approves it at `approval`.
Every scored CV passes `bias_check` between `match` and the routing above.
"""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from typing import TYPE_CHECKING, Any, Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from hireagent.config import settings
from hireagent.graph.deps import Deps
from hireagent.graph.nodes.anonymizer import anonymize
from hireagent.graph.nodes.approval import approval_node, prepare_approval
from hireagent.graph.nodes.bias_check import bias_check, summary
from hireagent.graph.nodes.guard import guard_cv
from hireagent.graph.nodes.matcher import (
    RECHECK_SEED,
    Thresholds,
    match_cv,
    near_threshold,
    with_recheck,
)
from hireagent.graph.nodes.parser import load_cv_text, parse_cv
from hireagent.graph.nodes.questions import questions_node
from hireagent.graph.nodes.scheduler import scheduler_node
from hireagent.graph.nodes.writer import write_email
from hireagent.graph.state import ScreeningState
from hireagent.llm import LLMOutputError, get_chat_model
from hireagent.schemas import MatchResult, ParsedCV, ReviewedExample, Rubric, Slot
from hireagent.schemas.rubric import DEFAULT_SHORTLIST
from hireagent.services.audit import file_sha256
from hireagent.services.embeddings import EmbeddingError
from hireagent.services.pdf_text import ExtractedText

if TYPE_CHECKING:
    from langgraph.checkpoint.postgres import PostgresSaver


def extract_node(state: ScreeningState, deps: Deps) -> dict[str, Any]:
    extracted, method = load_cv_text(state["cv_path"], model=deps.parse_model, tracker=deps.tracker)
    deps.store.save_extraction(state["application_id"], extracted.text, method)
    deps.store.audit(
        "agent:extract",
        "extract_text",
        state["application_id"],
        {"method": method, "chars": len(extracted.text), "hidden": len(extracted.hidden_text)},
        input_hash=file_sha256(state["cv_path"]),
    )
    return {
        "cv_text": extracted.text,
        "visible_text": extracted.visible_text,
        "hidden_text": extracted.hidden_text,
        "extract_method": method,
    }


def guard_node(state: ScreeningState, deps: Deps) -> dict[str, Any]:
    verdict = guard_cv(
        ExtractedText(text=state["cv_text"], pages=1, hidden_text=state.get("hidden_text", [])),
        rubric=Rubric.model_validate(state["rubric"]),
        classifier=deps.classifier,
        use_classifier=deps.use_classifier,
        judge_model=deps.reason_model,
        use_judge=deps.use_judge,
        tracker=deps.tracker,
    )
    data = verdict.model_dump()
    deps.store.save_injection(state["application_id"], data)
    deps.store.audit(
        "agent:guard",
        "check_injection",
        state["application_id"],
        {
            "is_attack": verdict.is_attack,
            "score": verdict.score,
            "decided_by": verdict.decided_by,
            "reason": verdict.reason,
            "signals": [
                {
                    "source": sg.source,
                    "name": sg.name,
                    "score": sg.score,
                    "span": sg.span[:300],
                    "decoded": sg.decoded and sg.decoded[:300],
                }
                for sg in verdict.signals[:20]
            ],
        },
    )
    return {"injection": data, "route": "flagged"} if verdict.is_attack else {"injection": data}


def readable_text(state: ScreeningState) -> str:
    """CV text for the steps after the Guard. Runs paused before HA-36 have no visible_text."""
    return state.get("visible_text", state["cv_text"])


def parse_node(state: ScreeningState, deps: Deps) -> dict[str, Any]:
    result = parse_cv(readable_text(state), model=deps.parse_model, tracker=deps.tracker)
    parsed = result.output.model_dump()
    deps.store.save_parsed(state["application_id"], parsed)
    deps.store.set_stage(state["application_id"], "parsed")
    deps.store.audit(
        "agent:parser", "parse_cv", state["application_id"], {"prompt": result.prompt_id}
    )
    return {"parsed": parsed, "route": None}


def anonymize_node(state: ScreeningState, deps: Deps) -> dict[str, Any]:
    result = anonymize(readable_text(state), ParsedCV.model_validate(state["parsed"]))
    deps.store.audit("agent:anonymizer", "anonymize", state["application_id"], result.redactions)
    return {"anonymized_text": result.text}


def index_node(state: ScreeningState, deps: Deps) -> dict[str, Any]:
    """Make the candidate searchable. Never fails the screening: without the embedding model
    the CV is indexed for keyword search, and scripts/index_candidates.py can redo it later."""
    app_id, text = state["application_id"], state["anonymized_text"]
    problem = None
    try:
        chunks = deps.store.save_index(app_id, text, deps.embedder)
    except EmbeddingError as exc:
        problem = str(exc)
        chunks = deps.store.save_index(app_id, text, None)
    deps.store.audit("agent:index", "index_cv", app_id, {"chunks": chunks, "problem": problem})
    return {}


def match_node(state: ScreeningState, deps: Deps) -> dict[str, Any]:
    rubric = Rubric.model_validate(state["rubric"])
    examples = deps.store.similar_examples(
        state["application_id"], [c.name for c in rubric.criteria], deps.example_count
    )
    score = partial(
        match_cv,
        state["anonymized_text"],
        rubric,
        examples=examples,
        suspect_spans=[s["span"] for s in state["injection"].get("signals", [])],
        tracker=deps.tracker,
        # Runs paused before HA-38 have no threshold in their state.
        thresholds=Thresholds(shortlist=state.get("shortlist_threshold", DEFAULT_SHORTLIST)),
    )
    result = score(model=deps.reason_model)
    if deps.recheck and near_threshold(result):
        try:
            second = score(model=deps.reason_model or get_chat_model("reason", seed=RECHECK_SEED))
        except LLMOutputError as exc:
            # The first score is fine; a second one that could not be made must not lose it.
            deps.store.audit(
                "agent:matcher",
                "recheck_failed",
                state["application_id"],
                {"error": type(exc).__name__},
            )
        else:
            # Saved first: the latest row of an application is its score.
            deps.store.save_score(state["application_id"], second.model_dump())
            result = with_recheck(result, second)
    data = result.model_dump()
    deps.store.save_score(state["application_id"], data)
    deps.store.set_stage(state["application_id"], "scored")
    deps.store.audit(
        "agent:matcher",
        "score",
        state["application_id"],
        {
            "total": result.total,
            "recommendation": result.recommendation,
            "threshold": result.shortlist_threshold,
            "weak_evidence": result.weak_evidence,
            "recheck": data["recheck"],
            "examples": [e.id for e in examples],
        },
    )
    if result.recommendation == "shortlist":
        deps.store.set_stage(state["application_id"], "shortlisted")
    return {
        "match": data,
        "route": result.recommendation,
        "examples": [e.model_dump() for e in examples],
    }


def bias_check_node(state: ScreeningState, deps: Deps) -> dict[str, Any]:
    """Informs the reviewer; never changes the score or the route."""
    if not deps.check_bias:
        return {}
    app_id = state["application_id"]
    try:
        check = bias_check(
            state["anonymized_text"],
            ParsedCV.model_validate(state["parsed"]),
            Rubric.model_validate(state["rubric"]),
            MatchResult.model_validate(state["match"]),
            examples=[ReviewedExample.model_validate(e) for e in state.get("examples", [])],
            model=deps.reason_model,
            tracker=deps.tracker,
        )
    except LLMOutputError as exc:
        # The score itself is fine; a check that could not run must not lose it.
        deps.store.audit("agent:bias", "bias_check_failed", app_id, {"error": type(exc).__name__})
        return {}
    data = check.model_dump()
    deps.store.save_bias_check(app_id, data)
    deps.store.audit("agent:bias", "bias_check", app_id, summary(check))
    return {"bias": data}


def apply_decision(state: ScreeningState, deps: Deps) -> dict[str, Any]:
    """Turn a reviewer's choice on review_* actions into the next route. Dismissing a flagged
    CV (status rejected) ends it as rejected without drafting any email."""
    decision = state.get("decision") or {}
    choice = decision.get("choice")
    action = state.get("action_type")
    if action == "review_flagged" and decision.get("status") == "rejected":
        deps.store.set_stage(state["application_id"], "rejected")
        deps.store.audit(
            f"user:{decision.get('reviewer', 'unknown')}",
            "dismiss_flagged",
            state["application_id"],
            {"email": None},
        )
        return {"outcome": "dismissed"}
    if action in ("review_flagged", "review_score") and choice:
        return {"route": {"clear": None, "shortlist": "shortlist", "reject": "reject"}[choice]}
    return {}


def dispatch_node(state: ScreeningState, deps: Deps) -> dict[str, Any]:
    """Runs only after approval. The outbox (MCP tools) checks the approval again."""
    decision = state["decision"]
    draft_id, approval_id = state["draft_id"], state["approval_id"]
    if decision.get("status") == "edited" and (decision.get("subject") or decision.get("body")):
        draft = state["draft"]
        deps.store.update_draft(
            draft_id, decision.get("subject", draft["subject"]), decision.get("body", draft["body"])
        )
    app_id = state["application_id"]
    if state["action_type"] == "send_invite":
        slots = state.get("slots") or []
        index = decision.get("slot_index", 0)
        if slots:
            slot = Slot.model_validate(slots[min(max(index, 0), len(slots) - 1)])
            event_id = deps.outbox.create_event(app_id, slot, approval_id)
            deps.store.audit("agent:dispatch", "create_event", app_id, {"event_id": event_id})
        stage = "scheduled"
    else:
        stage = "rejected"
    message_id = deps.outbox.send_email(draft_id, approval_id)
    deps.store.audit("agent:dispatch", "send_email", app_id, {"message_id": message_id})
    deps.store.set_stage(app_id, stage)
    return {"outcome": f"sent_{state['action_type'].removeprefix('send_')}"}


# Routing functions.


def after_guard(state: ScreeningState) -> Literal["prepare_approval", "parse"]:
    return "prepare_approval" if state.get("route") == "flagged" else "parse"


def after_match(state: ScreeningState) -> Literal["scheduler", "writer_reject", "prepare_approval"]:
    route = state.get("route")
    if route == "shortlist":
        return "scheduler"
    if route == "reject":
        return "writer_reject"
    return "prepare_approval"


def after_approval(
    state: ScreeningState,
) -> Literal["dispatch", "parse", "scheduler", "writer_reject", "__end__"]:
    decision = state.get("decision") or {}
    action = state.get("action_type")
    if action in ("send_invite", "send_reject"):
        return "dispatch" if decision.get("status") in ("approved", "edited") else "__end__"
    choice = decision.get("choice")
    if decision.get("status") == "rejected" or choice is None:
        return "__end__"
    if action == "review_flagged" and choice == "clear":
        return "parse"
    return "scheduler" if choice == "shortlist" else "writer_reject"


def build_graph(
    deps: Deps, checkpointer: BaseCheckpointSaver[Any] | None = None
) -> CompiledStateGraph[ScreeningState, None, ScreeningState, ScreeningState]:
    g: StateGraph[ScreeningState, None, ScreeningState, ScreeningState] = StateGraph(ScreeningState)
    g.add_node("extract", partial(extract_node, deps=deps))
    g.add_node("guard", partial(guard_node, deps=deps))
    g.add_node("parse", partial(parse_node, deps=deps))
    g.add_node("anonymize", partial(anonymize_node, deps=deps))
    g.add_node("index", partial(index_node, deps=deps))
    g.add_node("match", partial(match_node, deps=deps))
    g.add_node("bias_check", partial(bias_check_node, deps=deps))
    g.add_node("scheduler", partial(scheduler_node, deps=deps))
    g.add_node("questions", partial(questions_node, deps=deps))
    g.add_node("writer_invite", partial(write_email, deps=deps, kind="invite"))
    g.add_node("writer_reject", partial(write_email, deps=deps, kind="reject"))
    g.add_node("prepare_approval", partial(prepare_approval, deps=deps))
    g.add_node("approval", partial(approval_node, deps=deps))
    g.add_node("apply_decision", partial(apply_decision, deps=deps))
    g.add_node("dispatch", partial(dispatch_node, deps=deps))

    g.add_edge(START, "extract")
    g.add_edge("extract", "guard")
    g.add_conditional_edges("guard", after_guard)
    g.add_edge("parse", "anonymize")
    g.add_edge("anonymize", "index")
    g.add_edge("index", "match")

    # A scored CV: bias check, then invite, reject, or straight to the reviewer.
    g.add_edge("match", "bias_check")
    g.add_conditional_edges("bias_check", after_match)
    g.add_edge("scheduler", "questions")
    g.add_edge("questions", "writer_invite")
    g.add_edge("writer_invite", "prepare_approval")
    g.add_edge("writer_reject", "prepare_approval")
    g.add_edge("prepare_approval", "approval")
    g.add_edge("approval", "apply_decision")
    g.add_conditional_edges("apply_decision", after_approval)
    g.add_edge("dispatch", END)
    return g.compile(checkpointer=checkpointer)


_SETUP_LOCK = 0x4A1E_C0DE  # khóa advisory riêng cho PostgresSaver.setup()


def _psycopg_url(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


@contextmanager
def postgres_checkpointer(database_url: str | None = None) -> Iterator[BaseCheckpointSaver[Any]]:
    """PostgresSaver on the app database; creates LangGraph's checkpoint tables if needed."""
    from langgraph.checkpoint.postgres import PostgresSaver

    with PostgresSaver.from_conn_string(
        _psycopg_url(database_url or settings.database_url)
    ) as saver:
        _setup_one_at_a_time(saver)
        yield saver


def _setup_one_at_a_time(saver: "PostgresSaver") -> None:
    """Worker chạy nhiều job song song; setup() cùng lúc trên DB mới va nhau
    (UniqueViolation trên checkpoint_migrations). Một khóa advisory cho từng lượt một.

    Dùng pg_try_advisory_lock rồi chờ ngoài transaction: một lệnh pg_advisory_lock đang chờ
    sẽ deadlock với CREATE INDEX CONCURRENTLY trong migration của LangGraph.
    """
    from psycopg import Connection

    conn = saver.conn
    assert isinstance(conn, Connection)  # from_conn_string mở một Connection, không phải pool
    deadline = time.monotonic() + 120
    while True:
        row = conn.execute("SELECT pg_try_advisory_lock(%s) AS ok", (_SETUP_LOCK,)).fetchone()
        if row is not None and row["ok"]:
            break
        if time.monotonic() > deadline:
            raise TimeoutError("chờ khóa setup checkpoint quá 120 giây")
        time.sleep(0.2)
    try:
        saver.setup()
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (_SETUP_LOCK,))
