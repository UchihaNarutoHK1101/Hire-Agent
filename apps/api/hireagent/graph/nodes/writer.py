"""Draft invite / reject emails (HA-19).

The Writer never sees CV text, only the role, the candidate's first name, the slots and what
the reviewer asked to change, so an injected CV cannot steer what the email says. Drafts go to
the approval queue.
"""

from datetime import datetime
from typing import Any, Literal

from hireagent.config import Settings, settings
from hireagent.graph.deps import Deps
from hireagent.graph.state import ScreeningState
from hireagent.llm import load_prompt, structured_call
from hireagent.schemas.email import EmailDraft, EmailText

Kind = Literal["invite", "reject"]


def first_name(full_name: str | None, language: str) -> str:
    if not full_name:
        return "bạn" if language == "vi" else "there"
    parts = full_name.split()
    # Vietnamese names put the given name last; most others put it first.
    return parts[-1] if language == "vi" else parts[0]


def format_slots(slots: list[dict[str, Any]], language: str) -> str:
    if not slots:
        return "none"
    out = []
    for i, s in enumerate(slots, start=1):
        start = datetime.fromisoformat(s["start"])
        end = datetime.fromisoformat(s["end"])
        if language == "vi":
            out.append(f"{i}. {start:%H:%M}–{end:%H:%M} ngày {start:%d/%m/%Y}")
        else:
            out.append(f"{i}. {start:%A %d %B %Y, %H:%M}–{end:%H:%M}")
    return "; ".join(out)


def write_email(
    state: ScreeningState, deps: Deps, kind: Kind, cfg: Settings = settings
) -> dict[str, Any]:
    language = state.get("language", "vi")
    parsed = state.get("parsed") or {}
    feedback = state.get("feedback")
    values = {
        "kind": kind,
        "language": language,
        "job_title": state.get("job_title", ""),
        "first_name": first_name(parsed.get("full_name"), language),
        "slots": format_slots(state.get("slots", []), language) if kind == "invite" else "none",
        "situation": (kind == "invite" and state.get("situation")) or "none",
        "feedback": feedback or "none",
        "previous": state["draft"]["body"] if feedback else "none",
    }
    text = structured_call(
        "reason",
        EmailText,
        load_prompt("writer"),
        values,
        model=deps.reason_model,
        tracker=deps.tracker,
        run_name=f"writer.{kind}",
        cfg=cfg,
    ).output
    draft = EmailDraft(
        kind=kind,
        to=state.get("candidate_email") or parsed.get("email"),
        subject=text.subject,
        body=text.body,
    )
    draft_id = deps.store.save_draft(state["application_id"], draft)
    deps.store.audit(
        "agent:writer",
        f"draft_{kind}",
        state["application_id"],
        {"draft_id": draft_id, "feedback": None},
    )
    return {"draft": draft.model_dump(), "draft_id": draft_id, "feedback": None}
