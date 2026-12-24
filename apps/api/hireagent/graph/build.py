"""Build the screening StateGraph (HA-17) with a PostgresSaver checkpointer.

    extract -> guard --flagged-----------------------------------------> prepare_approval
                     \\-> parse -> anonymize -> index -> match
    match --shortlist-> scheduler -> questions -> writer_invite -> prepare_approval
          \\--reject---> writer_reject ------------> prepare_approval
          \\--review-------------------------------> prepare_approval
    prepare_approval -> approval (interrupt) -> send_email | back to parse/scheduler/writer | END
    send_email --invite sent--> prepare_reply -> await_reply (interrupt) -> create_event
               \\--failed--> prepare_approval                          \\-> scheduler | END
    create_event --booked--> writer_confirmation -> prepare_approval (send or skip) -> END
                 \\--slot taken--> scheduler, --failed--> prepare_reply

No email is sent before a person approves it at `approval`, and no event is created before the
candidate's choice is entered at `await_reply`. Sending and booking are separate nodes, so one
can fail and be repeated without the other.
Every scored CV passes `bias_check` between `match` and the routing above.
"""

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from typing import TYPE_CHECKING, Any, Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import START, StateGraph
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
from hireagent.graph.nodes.writer import write_confirmation, write_email
from hireagent.graph.state import ScreeningState
from hireagent.llm import LLMOutputError, get_chat_model
from hireagent.schemas import MatchResult, ParsedCV, ReviewedExample, Rubric, Slot
from hireagent.schemas.email import SlotTakenError
from hireagent.schemas.rubric import DEFAULT_SHORTLIST
from hireagent.services.audit import file_sha256
from hireagent.services.embeddings import EmbeddingError
from hireagent.services.pdf_text import ExtractedText

if TYPE_CHECKING:
    from langgraph.checkpoint.postgres import PostgresSaver

log = logging.getLogger(__name__)

SLOT_TAKEN = "The slot the candidate picked was taken by someone else in the meantime; apologise."
NO_SLOT_SUITED = "None of the slots in the earlier invitation suited the candidate."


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
    """Turn a reviewer's choice into what the next nodes need. Dismissing a flagged CV and
    closing an application end it as rejected without any email."""
    decision = state.get("decision") or {}
    choice = decision.get("choice")
    action = state.get("action_type")
    refused = decision.get("status") == "rejected"
    dismissed = action == "review_flagged" and refused
    if dismissed or (refused and choice == "close"):
        deps.store.set_stage(state["application_id"], "rejected")
        deps.store.audit(
            f"user:{decision.get('reviewer', 'unknown')}",
            "dismiss_flagged" if dismissed else "close_application",
            state["application_id"],
            {"email": None},
        )
        return {"outcome": "dismissed" if dismissed else "closed"}
    if choice == "skip":
        return {"outcome": "scheduled"}
    if choice == "rewrite":
        return {"feedback": decision.get("comment")}
    if choice == "new_slots":
        # Before the first invitation goes out there is nothing to explain to the candidate.
        return {"situation": NO_SLOT_SUITED} if action == "confirm_slot" else {}
    if choice == "clear":
        return {"route": None}
    if choice == "shortlist" or choice == "reject":
        if choice == "shortlist":
            deps.store.set_stage(state["application_id"], "shortlisted")
        return {"route": choice}
    return {}


def _reason(exc: BaseException) -> str:
    """The MCP client wraps what went wrong in exception groups."""
    while isinstance(exc, BaseExceptionGroup):
        exc = exc.exceptions[0]
    return f"{type(exc).__name__}: {exc}"[:300]


def send_email_node(state: ScreeningState, deps: Deps) -> dict[str, Any]:
    """Runs only after approval. The outbox (MCP tools) checks the approval again. When the
    email cannot be sent, the draft goes back to the approval queue with the reason."""
    decision, draft = state["decision"], state["draft"]
    app_id, draft_id, action = state["application_id"], state["draft_id"], state["action_type"]
    if decision.get("status") == "edited":
        draft = {
            **draft,
            "subject": decision.get("subject", draft["subject"]),
            "body": decision.get("body", draft["body"]),
        }
        deps.store.update_draft(draft_id, draft["subject"], draft["body"])
    try:
        message_id = deps.outbox.send_email(draft_id, state["approval_id"])
    except Exception as exc:
        log.exception("send_email failed for application %s", app_id)
        deps.store.audit("agent:dispatch", "send_email_failed", app_id, {"error": _reason(exc)})
        return {
            "draft": draft,
            "outcome": "send_failed",
            "notice": f"Gửi thư chưa được, duyệt lại để gửi lần nữa. Lỗi: {_reason(exc)}",
        }
    deps.store.audit("agent:dispatch", "send_email", app_id, {"message_id": message_id})
    if action == "send_reject":
        deps.store.set_stage(app_id, "rejected")
    return {"draft": draft, "outcome": f"sent_{action.removeprefix('send_')}"}


def create_event_node(state: ScreeningState, deps: Deps) -> dict[str, Any]:
    """Book the slot the candidate picked. A slot someone else has by now sends the candidate
    back for new ones; any other failure goes back to the queue with the reason."""
    app_id = state["application_id"]
    slot = Slot.model_validate(state["slots"][state["decision"]["slot_index"]])
    try:
        event_id = deps.outbox.create_event(app_id, slot, state["approval_id"])
    except SlotTakenError:
        deps.store.audit("agent:dispatch", "slot_taken", app_id, {"start": slot.start.isoformat()})
        return {
            "outcome": "slot_taken",
            "situation": SLOT_TAKEN,
            "notice": "Khung giờ ứng viên chọn vừa có người khác đặt. Thư này mời ứng viên chọn "
            "giờ mới.",
        }
    except Exception as exc:
        log.exception("create_event failed for application %s", app_id)
        deps.store.audit("agent:dispatch", "create_event_failed", app_id, {"error": _reason(exc)})
        return {
            "outcome": "booking_failed",
            "notice": f"Tạo lịch chưa được, xác nhận lại để thử lần nữa. Lỗi: {_reason(exc)}",
        }
    deps.store.audit("agent:dispatch", "create_event", app_id, {"event_id": event_id})
    deps.store.set_stage(app_id, "scheduled")
    # Only the booked slot from here on, for the confirmation email.
    return {"outcome": "scheduled", "slots": [slot.model_dump(mode="json")]}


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


def after_scheduler(state: ScreeningState) -> Literal["questions", "writer_invite"]:
    """New slots for a candidate who already has questions: keep them, unless the reviewer
    changed scores with this decision. Without any (an older run, or a failed try), ask now."""
    invited = state.get("has_questions") and state.get("action_type") in (
        "send_invite",
        "confirm_slot",
    )
    rescored = bool((state.get("decision") or {}).get("scores"))
    return "writer_invite" if invited and not rescored else "questions"


def after_approval(
    state: ScreeningState,
) -> Literal[
    "send_email", "create_event", "parse", "scheduler", "writer_invite", "writer_reject", "__end__"
]:
    decision = state.get("decision") or {}
    action, choice = state.get("action_type"), decision.get("choice")
    refused = decision.get("status") == "rejected"
    if not refused and action in ("send_invite", "send_reject", "send_confirmation"):
        return "send_email"
    if not refused and action == "confirm_slot":
        return "create_event"
    if action == "review_flagged" and refused:
        return "__end__"
    if choice == "clear":
        return "parse"
    if choice == "rewrite":
        return "writer_invite" if action == "send_invite" else "writer_reject"
    if choice in ("shortlist", "new_slots"):
        return "scheduler"
    return "writer_reject" if choice == "reject" else "__end__"


def after_send(state: ScreeningState) -> Literal["prepare_approval", "prepare_reply", "__end__"]:
    if state["outcome"] == "send_failed":
        return "prepare_approval"
    return "prepare_reply" if state["outcome"] == "sent_invite" else "__end__"


def after_booking(
    state: ScreeningState,
) -> Literal["scheduler", "prepare_reply", "writer_confirmation"]:
    if state["outcome"] == "slot_taken":
        return "scheduler"
    return "prepare_reply" if state["outcome"] == "booking_failed" else "writer_confirmation"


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
    g.add_node("send_email", partial(send_email_node, deps=deps))
    g.add_node("prepare_reply", partial(prepare_approval, deps=deps, action="confirm_slot"))
    g.add_node("await_reply", partial(approval_node, deps=deps))
    g.add_node("create_event", partial(create_event_node, deps=deps))
    g.add_node("writer_confirmation", partial(write_confirmation, deps=deps))

    g.add_edge(START, "extract")
    g.add_edge("extract", "guard")
    g.add_conditional_edges("guard", after_guard)
    g.add_edge("parse", "anonymize")
    g.add_edge("anonymize", "index")
    g.add_edge("index", "match")

    # A scored CV: bias check, then invite, reject, or straight to the reviewer.
    g.add_edge("match", "bias_check")
    g.add_conditional_edges("bias_check", after_match)
    g.add_conditional_edges("scheduler", after_scheduler)
    g.add_edge("questions", "writer_invite")
    g.add_edge("writer_invite", "prepare_approval")
    g.add_edge("writer_reject", "prepare_approval")
    g.add_edge("prepare_approval", "approval")
    g.add_edge("approval", "apply_decision")
    g.add_conditional_edges("apply_decision", after_approval)

    # An invitation that went out waits for the candidate, who may take days to answer.
    g.add_conditional_edges("send_email", after_send)
    g.add_edge("prepare_reply", "await_reply")
    g.add_edge("await_reply", "apply_decision")
    g.add_conditional_edges("create_event", after_booking)
    g.add_edge("writer_confirmation", "prepare_approval")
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
