"""Questions for the interviewer about what the CV leaves open (HA-41).

Like the Writer, this LLM never sees CV text, nor the Matcher's reasons and quotes, which repeat
it. It gets the job's own criteria and the scores, so an injected CV cannot steer the questions.
"""

import json
from typing import Any

from hireagent.config import Settings, settings
from hireagent.graph.deps import Deps
from hireagent.graph.state import ScreeningState
from hireagent.llm import LLMOutputError, load_prompt, structured_call
from hireagent.schemas.rubric import Rubric
from hireagent.schemas.score import InterviewQuestions

MIN_QUESTIONS, MAX_QUESTIONS = 3, 5
WEAK_SCORE = 3


def weak_criteria(
    rubric: Rubric, match: dict[str, Any], reviewer_scores: dict[str, int] | None = None
) -> list[dict[str, Any]]:
    """Criteria to ask about: low score or thin evidence, must-haves first."""
    by_name = {s["criterion"]: s for s in match["scores"]}
    rows = []
    for c in rubric.criteria:
        scored = by_name.get(c.name)
        if scored is None:
            continue
        score = (reviewer_scores or {}).get(c.name, scored["score"])
        thin = bool(scored.get("warnings"))
        rows.append((not (thin or score <= WEAK_SCORE), not c.must_have, score, c, thin))
    rows.sort(key=lambda r: r[:3])
    weak = sum(not r[0] for r in rows)
    keep = rows[: min(max(weak, MIN_QUESTIONS), MAX_QUESTIONS)]
    return [
        {"name": c.name, "description": c.description, "score": score, "thin_evidence": thin}
        for _, _, score, c, thin in keep
    ]


def questions_node(state: ScreeningState, deps: Deps, cfg: Settings = settings) -> dict[str, Any]:
    app_id = state["application_id"]
    criteria = weak_criteria(
        Rubric.model_validate(state["rubric"]), state["match"], state.get("reviewer_scores")
    )
    try:
        answer = structured_call(
            "reason",
            InterviewQuestions,
            load_prompt("questions"),
            {
                "language": state.get("language", "vi"),
                "job_title": state.get("job_title", ""),
                "criteria_json": json.dumps(criteria, ensure_ascii=False, indent=1),
            },
            model=deps.reason_model,
            tracker=deps.tracker,
            run_name="questions",
            cfg=cfg,
        ).output
    except LLMOutputError as exc:
        # Nice to have: the invitation must not wait for it.
        deps.store.audit("agent:questions", "questions_failed", app_id, {"error": str(exc)[:200]})
        return {}
    asked = {
        q.criterion.strip().lower(): q.question.strip()
        for q in answer.questions
        if q.question.strip()
    }
    questions = [
        {"criterion": c["name"], "question": asked[key]}
        for c in criteria
        if (key := c["name"].strip().lower()) in asked
    ]
    deps.store.save_questions(app_id, questions)
    deps.store.audit(
        "agent:questions",
        "suggest_questions",
        app_id,
        {"criteria": [q["criterion"] for q in questions]},
    )
    return {"has_questions": bool(questions)}
