"""TypedDict state of the screening graph.

Values are JSON-friendly so PostgresSaver can store them.
"""

from typing import Any, Literal, TypedDict

Route = Literal["flagged", "shortlist", "review", "reject"]
ActionType = Literal[
    "review_flagged",
    "review_score",
    "send_invite",
    "send_reject",
    "confirm_slot",
    "send_confirmation",
]
Choice = Literal["shortlist", "reject", "clear", "rewrite", "new_slots", "close", "skip"]


class Decision(TypedDict, total=False):
    """Resume value for `interrupt()` (HA-18), sent by the approvals API."""

    status: Literal["approved", "rejected", "edited"]
    reviewer: str
    comment: str
    # For review_* actions: what the reviewer decided. For the others with status=rejected:
    # what to do instead (see CHOICES in routers/approvals.py).
    choice: Choice
    # The reviewer's own scores, for the criteria they changed (HA-37).
    scores: dict[str, int]
    # With the opposite choice on send_invite or send_reject: the AI's conclusion was wrong.
    wrong_conclusion: bool
    # For send_* actions with status=edited.
    subject: str
    body: str
    # For confirm_slot: which of the offered slots the candidate picked.
    slot_index: int


class ScreeningState(TypedDict, total=False):
    application_id: str
    cv_path: str
    job_title: str
    rubric: dict[str, Any]
    shortlist_threshold: float  # of the job when the run started, like the rubric
    candidate_email: str | None
    language: Literal["vi", "en"]

    cv_text: str  # everything in the file, hidden text included: only for the Guard
    visible_text: str  # what a person sees: for every step after the Guard
    hidden_text: list[str]
    extract_method: str
    injection: dict[str, Any]
    parsed: dict[str, Any]
    anonymized_text: str
    examples: list[dict[str, Any]]  # reviewer-scored CVs the Matcher saw
    match: dict[str, Any]
    reviewer_scores: dict[str, int]  # every criterion, after the reviewer's changes
    has_questions: bool  # for the interviewer (HA-41); absent in runs from before it
    bias: dict[str, Any]
    route: Route

    slots: list[dict[str, Any]]
    offered_slots: list[dict[str, Any]]  # every slot proposed so far, not proposed again
    situation: str | None  # for the Writer: why the candidate gets another invitation
    feedback: str | None  # for the Writer: what the reviewer wants changed in the last draft
    notice: str | None  # for the reviewer: why this approval is back in the queue
    draft: dict[str, Any]
    draft_id: str
    approval_id: str
    action_type: ActionType
    decision: Decision
    outcome: str
