"""Candidate search quality: hybrid against keyword-only and vector-only.

    ollama pull bge-m3
    uv run --package hireagent-api python evals/search.py --out evals/reports/search-bge-m3

Indexes the 30 clean CVs in a temporary schema of DATABASE_URL (the app's own tables are not
touched), asks the questions in data/search/queries.yaml and compares with their answers.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from hireagent.config import settings
from hireagent.db.models import Candidate, CandidateChunk
from hireagent.graph.nodes.anonymizer import anonymize_text
from hireagent.schemas import Education, ParsedCV
from hireagent.services.embeddings import Embedder, OllamaEmbedder
from hireagent.services.pdf_text import extract_text
from hireagent.services.search import Mode, index_candidate, search

ROOT = Path(__file__).resolve().parents[1]
MODES: tuple[Mode, ...] = ("keyword", "vector", "hybrid")
K = 5


def cv_texts() -> dict[str, str]:
    """Anonymised text per clean CV; the source JSON stands in for the Parser."""
    out = {}
    for pdf in sorted((ROOT / "data/cvs/pdf").glob("cv-*.pdf")):
        src = json.loads((ROOT / f"data/cvs/source/{pdf.stem}.json").read_text(encoding="utf-8"))
        parsed = ParsedCV.empty().model_copy(
            update={
                "full_name": src["full_name"],
                "location": src["location"],
                "education": [
                    Education(
                        school=e["school"], degree=None, field=None, start=None, end=None, gpa=None
                    )
                    for e in src["education"]
                ],
            }
        )
        out[pdf.stem] = anonymize_text(extract_text(pdf).text, parsed)[0]
    return out


@contextmanager
def scratch_session() -> Iterator[Session]:
    schema = f"search_eval_{uuid.uuid4().hex[:8]}"
    admin = create_engine(settings.database_url)
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    # `public` stays on the path for the pgvector type and operators.
    engine = create_engine(
        settings.database_url, connect_args={"options": f"-csearch_path={schema},public"}
    )
    try:
        with engine.begin() as conn:
            for table in (Candidate.__table__, CandidateChunk.__table__):
                table.create(conn, checkfirst=False)  # type: ignore[attr-defined]
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()


def evaluate(session: Session, embedder: Embedder, queries: list[dict[str, Any]]) -> dict[str, Any]:
    ids: dict[uuid.UUID, str] = {}
    start = time.perf_counter()
    for name, body in cv_texts().items():
        cand = Candidate(raw_file_url=name)
        session.add(cand)
        session.flush()
        ids[cand.id] = name
        index_candidate(session, cand.id, body, embedder)
    session.flush()
    index_s = (time.perf_counter() - start) / max(len(ids), 1)

    rows: list[dict[str, Any]] = []
    latency: list[float] = []
    for query in queries:
        row: dict[str, Any] = {**query, "found": {}, "similarity": None}
        for mode in MODES:
            t = time.perf_counter()
            result = search(session, query["q"], embedder, limit=K, mode=mode)
            if mode == "hybrid":
                latency.append((time.perf_counter() - t) * 1000)
            assert result.problem is None, result.problem
            row["found"][mode] = [ids[h.candidate_id] for h in result.hits]
            if mode == "vector" and result.hits:
                row["similarity"] = result.hits[0].passages[0].similarity
        rows.append(row)
    return {
        "cvs": len(ids),
        "index_seconds_per_cv": round(index_s, 2),
        "query_ms_p50": round(statistics.median(latency)),
        "summary": {
            mode: {
                kind: _score([r for r in rows if r["kind"] == kind], mode)
                for kind in ("exact", "meaning", "none")
            }
            for mode in MODES
        },
        "rows": rows,
    }


def _score(rows: list[dict[str, Any]], mode: str) -> dict[str, float]:
    if rows and rows[0]["kind"] == "none":
        return {"empty": round(sum(not r["found"][mode] for r in rows) / len(rows), 3)}
    recall = [len(set(r["relevant"]) & set(r["found"][mode])) / len(r["relevant"]) for r in rows]
    ranks = [
        next((1 / i for i, c in enumerate(r["found"][mode], 1) if c in r["relevant"]), 0.0)
        for r in rows
    ]
    return {
        "recall@5": round(statistics.fmean(recall), 3),
        "mrr": round(statistics.fmean(ranks), 3),
    }


def to_markdown(result: dict[str, Any], model: str) -> str:
    counts = {k: sum(r["kind"] == k for r in result["rows"]) for k in ("exact", "meaning", "none")}
    lines = [
        f"# Tìm ứng viên: `{model}`",
        "",
        f"{result['cvs']} CV sạch, {len(result['rows'])} câu hỏi ({counts['exact']} đúng từ, "
        f"{counts['meaning']} diễn đạt khác hoặc khác ngôn ngữ, {counts['none']} không có đáp án).",
        f"Lập chỉ mục {result['index_seconds_per_cv']} giây/CV, tìm kiếm p50 "
        f"{result['query_ms_p50']} ms (đo trên CPU).",
        "",
        "| Cách tìm | Đúng từ: recall@5 / MRR | Diễn đạt khác: recall@5 / MRR | "
        "Không có đáp án: trả về rỗng |",
        "|---|---|---|---|",
    ]
    for mode, s in result["summary"].items():
        lines.append(
            f"| `{mode}` | {s['exact']['recall@5']} / {s['exact']['mrr']} "
            f"| {s['meaning']['recall@5']} / {s['meaning']['mrr']} | {s['none']['empty']} |"
        )
    lines += ["", "| Câu hỏi | Đáp án | `hybrid` trả về |", "|---|---|---|"]
    for r in result["rows"]:
        found = ", ".join(f"**{c}**" if c in r["relevant"] else c for c in r["found"]["hybrid"])
        lines.append(f"| {r['q']} | {', '.join(r['relevant']) or '–'} | {found or '–'} |")
    return "\n".join([*lines, ""])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--out", type=Path, help="write <out>.md and <out>.json")
    args = ap.parse_args()
    queries = yaml.safe_load((ROOT / "data/search/queries.yaml").read_text(encoding="utf-8"))
    with scratch_session() as session:
        result = evaluate(session, OllamaEmbedder(), queries)
    md = to_markdown(result, settings.embedding_model)
    print(md)
    if args.out:
        args.out.with_suffix(".md").write_text(md, encoding="utf-8")
        args.out.with_suffix(".json").write_text(
            json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main()
