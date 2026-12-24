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


def format_slot(slot: dict[str, Any], language: str) -> str:
    start = datetime.fromisoformat(slot["start"])
    end = datetime.fromisoformat(slot["end"])
    if language == "vi":
        return f"{start:%H:%M}–{end:%H:%M} ngày {start:%d/%m/%Y}"
    return f"{start:%A %d %B %Y, %H:%M}–{end:%H:%M}"


def format_slots(slots: list[dict[str, Any]], language: str) -> str:
    if not slots:
        return "none"
    return "; ".join(f"{i}. {format_slot(s, language)}" for i, s in enumerate(slots, start=1))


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


CONFIRMATION = {
    "vi": (
        "Xác nhận lịch phỏng vấn: {job}",
        "Chào {name},\n\nCảm ơn bạn đã phản hồi. Lịch phỏng vấn cho vị trí {job} đã được xác nhận "
        "vào {slot} (giờ Việt Nam).\n\nNếu cần đổi giờ, bạn trả lời email này giúp chúng tôi."
        "\n\nTrân trọng,\nĐội ngũ tuyển dụng HireAgent",
    ),
    "en": (
        "Interview confirmed: {job}",
        "Hi {name},\n\nThank you for your reply. Your interview for the {job} role is confirmed "
        "for {slot} (Vietnam time).\n\nIf you need to change the time, please reply to this email."
        "\n\nBest regards,\nThe HireAgent recruiting team",
    ),
}


def write_confirmation(state: ScreeningState, deps: Deps) -> dict[str, Any]:
    """A template, not the LLM: the time must be exactly the one booked, and the letter must
    not depend on Ollama running once the interview is in the calendar."""
    language = state.get("language", "vi")
    parsed = state.get("parsed") or {}
    values = {
        "job": state.get("job_title", ""),
        "name": first_name(parsed.get("full_name"), language),
        "slot": format_slot(state["slots"][0], language),
    }
    subject, body = (t.format(**values) for t in CONFIRMATION[language])
    draft = EmailDraft(kind="follow_up", to=state["draft"]["to"], subject=subject, body=body)
    draft_id = deps.store.save_draft(state["application_id"], draft)
    deps.store.audit(
        "agent:writer", "draft_confirmation", state["application_id"], {"draft_id": draft_id}
    )
    return {"draft": draft.model_dump(), "draft_id": draft_id}
