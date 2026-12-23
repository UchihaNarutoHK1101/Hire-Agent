"""SQL implementation of the graph's Store protocol (HA-20).

Each call is its own transaction and writes the matching audit row in the same
transaction, so data and audit never disagree.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from hireagent.db.models import (
    Application,
    ApplicationStage,
    Approval,
    ApprovalStatus,
    Candidate,
    EmailDraft,
    EmailKind,
    EmailStatus,
    Score,
)
from hireagent.schemas.email import EmailDraft as EmailDraftSchema
from hireagent.schemas.score import ReviewedExample
from hireagent.services.audit import write_audit
from hireagent.services.embeddings import Embedder
from hireagent.services.examples import save_example, similar_examples
from hireagent.services.search import index_candidate


class SqlStore:
    def __init__(self, session_factory: Callable[[], Session]) -> None:
        self._session = session_factory

    def _candidate(self, s: Session, application_id: str) -> Candidate:
        app = s.get(Application, uuid.UUID(application_id))
        if app is None:
            raise LookupError(f"application {application_id} not found")
        return app.candidate

    def save_extraction(self, application_id: str, text: str, method: str) -> None:
        with self._session() as s, s.begin():
            self._candidate(s, application_id).raw_text = text

    def save_injection(self, application_id: str, verdict: dict[str, Any]) -> None:
        with self._session() as s, s.begin():
            self._candidate(s, application_id).injection_flag = bool(verdict.get("is_attack"))

    def save_parsed(self, application_id: str, parsed: dict[str, Any]) -> None:
        with self._session() as s, s.begin():
            cand = self._candidate(s, application_id)
            cand.parsed = parsed
            cand.full_name = cand.full_name or parsed.get("full_name")
            cand.email = cand.email or parsed.get("email")
            cand.phone = cand.phone or parsed.get("phone")

    def save_index(self, application_id: str, text: str, embedder: Embedder | None) -> int:
        with self._session() as s, s.begin():
            return index_candidate(s, self._candidate(s, application_id).id, text, embedder)

    def save_score(self, application_id: str, match: dict[str, Any]) -> None:
        per_criterion = {
            sc["criterion"]: {
                k: sc[k] for k in ("score", "evidence", "reasoning", "evidence_valid", "warnings")
            }
            for sc in match["scores"]
        }
        with self._session() as s, s.begin():
            s.add(
                Score(
                    application_id=uuid.UUID(application_id),
                    total=match["total"],
                    shortlist_threshold=match["shortlist_threshold"],
                    per_criterion=per_criterion,
                    model=match["model"],
                    prompt_version=match["prompt_version"],
                )
            )

    def save_bias_check(self, application_id: str, check: dict[str, Any]) -> None:
        """On the score it is about: the latest one of the application."""
        with self._session() as s, s.begin():
            score = s.scalars(
                select(Score)
                .where(Score.application_id == uuid.UUID(application_id))
                .order_by(Score.created_at.desc())
                .limit(1)
            ).one()
            score.bias_check = check

    def save_example(self, application_id: str, example: ReviewedExample, reviewer: str) -> bool:
        with self._session() as s, s.begin():
            return save_example(s, uuid.UUID(application_id), example, reviewer)

    def similar_examples(
        self, application_id: str, criteria: list[str], limit: int
    ) -> list[ReviewedExample]:
        with self._session() as s:
            return similar_examples(s, uuid.UUID(application_id), criteria, limit)

    def save_questions(self, application_id: str, questions: list[dict[str, str]]) -> None:
        with self._session() as s, s.begin():
            s.get_one(Application, uuid.UUID(application_id)).interview_questions = questions

    def save_draft(self, application_id: str, draft: EmailDraftSchema) -> str:
        with self._session() as s, s.begin():
            row = EmailDraft(
                application_id=uuid.UUID(application_id),
                kind=EmailKind(draft.kind),
                subject=draft.subject,
                body=draft.body,
            )
            s.add(row)
            s.flush()
            return str(row.id)

    def update_draft(self, draft_id: str, subject: str, body: str) -> None:
        with self._session() as s, s.begin():
            row = s.get(EmailDraft, uuid.UUID(draft_id))
            if row is None:
                raise LookupError(draft_id)
            row.subject, row.body = subject, body

    def create_approval(
        self, application_id: str, action_type: str, payload: dict[str, Any]
    ) -> str:
        with self._session() as s, s.begin():
            row = Approval(
                application_id=uuid.UUID(application_id), action_type=action_type, payload=payload
            )
            s.add(row)
            s.flush()
            return str(row.id)

    def record_decision(self, approval_id: str, decision: dict[str, Any]) -> None:
        with self._session() as s, s.begin():
            row = s.get(Approval, uuid.UUID(approval_id))
            if row is None:
                raise LookupError(approval_id)
            status = ApprovalStatus(decision.get("status", "rejected"))
            row.status = status
            row.reviewer = decision.get("reviewer")
            row.comment = decision.get("comment")
            row.decided_at = datetime.now(UTC)
            draft_id = (row.payload or {}).get("draft_id")
            if draft_id and row.action_type.startswith("send_"):
                draft = s.get(EmailDraft, uuid.UUID(draft_id))
                if draft is not None:
                    approved = status in (ApprovalStatus.APPROVED, ApprovalStatus.EDITED)
                    draft.status = EmailStatus.APPROVED if approved else EmailStatus.DISCARDED

    def set_stage(self, application_id: str, stage: str) -> None:
        with self._session() as s, s.begin():
            app = s.get(Application, uuid.UUID(application_id))
            if app is None:
                raise LookupError(application_id)
            app.stage = ApplicationStage(stage)

    def audit(
        self,
        actor: str,
        action: str,
        entity_id: str,
        output: dict[str, Any],
        entity: str = "application",
        input_hash: str | None = None,
    ) -> None:
        with self._session() as s, s.begin():
            write_audit(
                s,
                actor=actor,
                action=action,
                entity=entity,
                entity_id=entity_id,
                output=output,
                input_hash=input_hash,
            )


def find_application_by_hash(
    session: Session, file_hash: str, job_id: uuid.UUID | None = None
) -> Application | None:
    """Used by the worker (HA-21) to skip CVs it has already screened for this job."""
    from hireagent.db.models import AuditLog

    entity_ids = session.scalars(
        select(AuditLog.entity_id).where(
            AuditLog.action == "extract_text", AuditLog.input_hash == file_hash
        )
    ).all()
    ids = [uuid.UUID(e) for e in entity_ids if e]
    if not ids:
        return None
    q = select(Application).where(Application.id.in_(ids))
    if job_id is not None:
        q = q.where(Application.job_id == job_id)
    return session.scalars(q.limit(1)).first()


__all__ = ["SqlStore", "find_application_by_hash"]
