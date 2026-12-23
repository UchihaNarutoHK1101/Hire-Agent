"""TypedDict state of the screening graph.

Values are JSON-friendly so PostgresSaver can store them.
"""

from typing import Any, Literal, TypedDict

Route = Literal["flagged", "shortlist", "review", "reject"]
ActionType = Literal["review_flagged", "review_score", "send_invite", "send_reject"]


class Decision(TypedDict, total=False):
    """Resume value for `interrupt()` (HA-18), sent by the approvals API."""

    status: Literal["approved", "rejected", "edited"]
    reviewer: str
    comment: str
    # For review_* actions: what the reviewer decided.
    choice: Literal["shortlist", "reject", "clear"]
    # The reviewer's own scores, for the criteria they changed (HA-37).
    scores: dict[str, int]
    # For send_* actions with status=rejected: the AI's conclusion itself is wrong.
    wrong_conclusion: bool
    # For send_* actions with status=edited.
    subject: str
    body: str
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
    bias: dict[str, Any]
    route: Route

    slots: list[dict[str, Any]]
    draft: dict[str, Any]
    draft_id: str
    approval_id: str
    action_type: ActionType
    decision: Decision
    outcome: str
