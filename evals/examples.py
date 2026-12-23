"""Do the reviewer's corrections help? Agreement with the reviewer with 0, 2 and 3 examples (HA-37).

    uv run --package hireagent-api python evals/examples.py
    uv run --package hireagent-api python evals/examples.py --job <job id> --limit 10

Reads the corrected CVs (table score_examples) from DATABASE_URL; nothing is written there. Each
one is scored again, leaving itself out, with its nearest 0, 2 and 3 other examples, and compared
with the reviewer's scores. Every number uses the same CVs: those with at least 3 other examples.

These CVs are the ones the AI got wrong, or the reviewer would not have corrected them. So the
row with 0 examples looks worse than the AI is on all CVs: compare the rows, not the level.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from hireagent.db.models import Application, Job, ScoreExample
from hireagent.graph.nodes.matcher import match_cv
from hireagent.llm import LLMOutputError, model_name
from hireagent.schemas import MatchResult, ReviewedExample, Rubric
from hireagent.services.examples import similar_examples

ROOT = Path(__file__).resolve().parents[1]
COUNTS = (0, 2, 3)

Scorer = Callable[[str, Rubric, list[ReviewedExample]], MatchResult]


def score(text: str, rubric: Rubric, examples: list[ReviewedExample]) -> MatchResult:
    return match_cv(text, rubric, examples=examples)


def compare(result: MatchResult, target: ScoreExample) -> dict[str, Any]:
    gaps = [
        abs(s.score - target.scores[s.criterion])
        for s in result.scores
        if s.criterion in target.scores
    ]
    # "review" leaves the choice to a person, so it neither agrees nor disagrees.
    decided = target.verdict is not None and result.recommendation != "review"
    return {
        "gaps": gaps,
        "same_verdict": result.recommendation == target.verdict if decided else None,
    }


def evaluate(
    session: Session,
    *,
    job_id: uuid.UUID | None = None,
    limit: int | None = None,
    run: Scorer = score,
) -> dict[str, Any]:
    query = select(ScoreExample).order_by(ScoreExample.created_at, ScoreExample.id)
    if job_id is not None:
        query = query.where(ScoreExample.job_id == job_id)
    all_examples = session.scalars(query).all()
    rows: list[dict[str, Any]] = []
    for target in all_examples:
        if limit is not None and len(rows) >= limit:
            break
        rubric = Rubric.model_validate({"criteria": session.get_one(Job, target.job_id).rubric})
        names = [c.name for c in rubric.criteria]
        others = similar_examples(session, target.application_id, names, max(COUNTS))
        flagged = session.get_one(Application, target.application_id).candidate.injection_flag
        if len(others) < max(COUNTS) or flagged or not set(names) & set(target.scores):
            continue
        try:
            by_count = {n: compare(run(target.cv_text, rubric, others[:n]), target) for n in COUNTS}
        except LLMOutputError as exc:
            print(f"skipped one CV: {str(exc)[:200]}", file=sys.stderr)
            continue
        rows.append({"application_id": str(target.application_id), "by_count": by_count})
        print(f"[{len(rows)}] {target.application_id}", file=sys.stderr)
    return {
        "examples": len(all_examples),
        "cvs": len(rows),
        "summary": {n: summary([r["by_count"][n] for r in rows]) for n in COUNTS} if rows else {},
        "rows": rows,
    }


def summary(results: list[dict[str, Any]]) -> dict[str, Any]:
    gaps = [g for r in results for g in r["gaps"]]
    verdicts = [r["same_verdict"] for r in results if r["same_verdict"] is not None]
    return {
        "criteria": len(gaps),
        "mean_gap": round(statistics.fmean(gaps), 3),
        "exact": round(sum(g == 0 for g in gaps) / len(gaps), 3),
        "within_1": round(sum(g <= 1 for g in gaps) / len(gaps), 3),
        "same_verdict": f"{sum(verdicts)}/{len(verdicts)}",
    }


def to_markdown(result: dict[str, Any], model: str) -> str:
    lines = [f"# Học từ lần sửa điểm: `{model}`", ""]
    if not result["cvs"]:
        need = max(COUNTS) + 1
        return "\n".join(
            [
                *lines,
                f"Chưa đo được: có {result['examples']} CV đã sửa điểm, cần ít nhất {need} CV "
                "có embedding trong cùng một vị trí.",
                "",
            ]
        )
    lines += [
        f"{result['cvs']} CV đã được người duyệt sửa, mỗi CV chấm lại mà không thấy chính nó.",
        "Đây là các CV AI từng chấm sai, nên hãy so các dòng với nhau, đừng đọc như độ khớp chung.",
        "",
        "| Số ví dụ | Lệch TB mỗi tiêu chí | Trùng điểm | Lệch tối đa 1 | Trùng kết luận |",
        "|---|---|---|---|---|",
    ]
    for n, s in result["summary"].items():
        lines.append(
            f"| {n} | {s['mean_gap']} | {s['exact']:.0%} | {s['within_1']:.0%} "
            f"| {s['same_verdict']} |"
        )
    return "\n".join([*lines, ""])


def main() -> None:
    from hireagent.db.session import SessionLocal

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--job", type=uuid.UUID, help="only this job")
    ap.add_argument("--limit", type=int, help="number of CVs; each one is 3 model calls or more")
    ap.add_argument("--out", type=Path, default=ROOT / "evals" / "reports" / "examples")
    args = ap.parse_args()
    with SessionLocal() as session:
        result = evaluate(session, job_id=args.job, limit=args.limit)
    md = to_markdown(result, model_name("reason"))
    print(md)
    if result["cvs"]:
        args.out.with_suffix(".md").write_text(md, encoding="utf-8")
        args.out.with_suffix(".json").write_text(
            json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main()
