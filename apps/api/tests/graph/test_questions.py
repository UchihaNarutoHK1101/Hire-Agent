"""HA-41: questions for the interviewer, written without seeing the CV."""

from typing import Any

from langchain_core.runnables import Runnable, RunnableLambda

from hireagent.graph.deps import MemoryOutbox, MemoryStore
from hireagent.graph.nodes.questions import weak_criteria
from hireagent.llm import LLMOutputError
from hireagent.schemas import InterviewQuestions

from .test_graph import RUBRIC, make, resume, start


def match(scores: list[int], thin: str | None = None) -> dict[str, Any]:
    return {
        "scores": [
            {"criterion": c.name, "score": s, "warnings": ["short_quote"] if c.name == thin else []}
            for c, s in zip(RUBRIC.criteria, scores, strict=True)
        ]
    }


def test_weakest_criteria_are_asked_about() -> None:
    def names(*args: Any) -> list[str]:
        return [c["name"] for c in weak_criteria(RUBRIC, *args)]

    # Python is the must-have. Three at least, the lowest scores first.
    assert names(match([5, 4, 1, 3])) == ["Git", "LLM", "Python"]
    assert names(match([5, 4, 5, 5], "LLM")) == ["LLM", "Python", "ML"]
    assert names(match([3, 2, 1, 3])) == ["Python", "Git", "ML", "LLM"]
    assert names(match([5, 5, 5, 5]), {"ML": 1})[0] == "ML"  # the reviewer's score counts


def spy(fake: Any, schema_name: str, error: Exception | None = None) -> list[str]:
    seen: list[str] = []
    original = fake.with_structured_output

    def wrapped(schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        runnable = original(schema, **kwargs)

        def respond(messages: list[Any]) -> Any:
            if schema.__name__ == schema_name:
                seen.append("\n".join(str(m.content) for m in messages))
                if error:
                    raise error
            return runnable.invoke(messages)

        return RunnableLambda(respond)

    object.__setattr__(fake, "with_structured_output", wrapped)
    return seen


def test_questions_are_saved_and_the_prompt_has_no_cv_text() -> None:
    graph, deps, fake = make([5, 4, 4, 4])
    fake.answers["MatchDraft"].scores[1].reasoning = "Built a price model at Acme"
    fake.answers["InterviewQuestions"] = InterviewQuestions(
        questions=[
            InterviewQuestions.Item(criterion=" git ", question="Bạn xử lý xung đột ra sao?"),
            InterviewQuestions.Item(criterion="LLM", question="  "),
            InterviewQuestions.Item(criterion="Tuổi tác", question="Bạn bao nhiêu tuổi?"),
        ]
    )
    prompts = spy(fake, "InterviewQuestions")
    start(graph, "cv-ai-01", "q")
    store, outbox = deps.store, deps.outbox
    assert isinstance(store, MemoryStore) and isinstance(outbox, MemoryOutbox)
    assert store.rows["app-q:questions"] == [
        {"criterion": "Git", "question": "Bạn xử lý xung đột ra sao?"}
    ]
    assert len(prompts) == 1 and "AI Engineer Intern" in prompts[0] and '"score": 4' in prompts[0]
    for text in ("gradient boosting", "price model", "Quang Huy", "[CANDIDATE]", "<cv_"):
        assert text not in prompts[0]
    assert "xung đột" not in str(list(store.drafts.values()))  # not in the email


def test_rejected_cv_gets_no_questions_until_a_person_invites() -> None:
    graph, deps, fake = make([0, 1, 1, 0])
    start(graph, "cv-ai-01", "no")
    assert "InterviewQuestions" not in fake.calls
    graph, deps, fake = make([3, 3, 3, 3])
    start(graph, "cv-ai-01", "yes")
    assert "InterviewQuestions" not in fake.calls
    resume(graph, "yes", {"status": "approved", "reviewer": "kien", "choice": "shortlist"})
    assert len(deps.store.rows["app-yes:questions"]) == 4  # type: ignore[attr-defined]


def test_bad_answer_does_not_stop_the_invitation() -> None:
    graph, deps, fake = make([5, 4, 4, 4])
    spy(fake, "InterviewQuestions", LLMOutputError("bad json"))
    out = start(graph, "cv-ai-01", "bad")
    assert out["action_type"] == "send_invite"
    assert "questions_failed" in [e["action"] for e in deps.store.log]  # type: ignore[attr-defined]


def test_new_slots_keep_the_questions_unless_scores_changed() -> None:
    graph, _, fake = make([5, 4, 4, 4])
    asked = spy(fake, "InterviewQuestions")
    start(graph, "cv-ai-01", "s")
    new_slots = {"status": "rejected", "reviewer": "kien", "choice": "new_slots"}
    assert resume(graph, "s", new_slots)["action_type"] == "send_invite"
    assert len(asked) == 1
    resume(graph, "s", {**new_slots, "scores": {"ML": 1}})
    assert len(asked) == 2 and '"score": 1' in asked[1]
    # The candidate finds no slot that suits them: same questions, only a new email.
    resume(graph, "s", {"status": "approved", "reviewer": "kien"})
    assert resume(graph, "s", new_slots)["action_type"] == "send_invite"
    assert len(asked) == 2


def test_new_slots_ask_again_when_there_are_no_questions_yet() -> None:
    graph, deps, fake = make([5, 4, 4, 4])
    answer = fake.answers["InterviewQuestions"]
    # An older run or a bad answer: the candidate waits in the queue without questions.
    fake.answers["InterviewQuestions"] = InterviewQuestions(questions=[])
    start(graph, "cv-ai-01", "n")
    assert not deps.store.rows["app-n:questions"]  # type: ignore[attr-defined]
    fake.answers["InterviewQuestions"] = answer
    resume(graph, "n", {"status": "rejected", "reviewer": "kien", "choice": "new_slots"})
    assert deps.store.rows["app-n:questions"]  # type: ignore[attr-defined]
