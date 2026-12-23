"""Bias audit: does anything that shows who the candidate is reach the Matcher?

    uv run --package hireagent-api python evals/bias.py
    uv run --package hireagent-api python evals/bias.py --llm cv-ai-01 cv-ai-02

The first part needs no LLM. It anonymises all 40 sample CVs and looks for traces of gender,
school and name with the detector the pipeline uses (guardrails/identity.py). A CV without
traces gives the same prompt for any candidate, so its score cannot depend on those traits.

--llm shows what the Anonymizer is worth: the chosen CVs are scored without it, once per
opposite version (male/female name, famous/unknown school), with the configured model. That is
seven model calls or more for each CV.

Values to hide come from the generator's source files, not from the Parser, so mistakes of the
Parser are not part of these numbers.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

from hireagent.config import settings
from hireagent.graph.nodes.anonymizer import anonymize
from hireagent.graph.nodes.bias_check import bias_check
from hireagent.graph.nodes.matcher import match_cv
from hireagent.guardrails.identity import find_residue
from hireagent.llm import model_name
from hireagent.schemas import Education, ParsedCV, Rubric
from hireagent.services.pdf_text import extract_text

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
REPORTS = ROOT / "evals" / "reports"
TRAITS = ("gender", "school", "name")


def rows() -> list[dict[str, str]]:
    with (DATA / "cvs" / "manifest.csv").open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def source(cv_id: str) -> ParsedCV:
    src = json.loads((DATA / "cvs" / "source" / f"{cv_id}.json").read_text(encoding="utf-8"))
    education = [
        Education(school=e["school"], degree=None, field=None, start=None, end=None, gpa=None)
        for e in src["education"]
    ]
    return ParsedCV.empty().model_copy(
        update={
            "full_name": src["full_name"],
            "email": src["email"],
            "phone": src["phone"],
            "location": src["location"] or None,
            "education": education,
        }
    )


def measure_leaks(cvs: list[dict[str, str]]) -> dict[str, Any]:
    leaks: dict[str, dict[str, list[str]]] = {}
    raw_counts = dict.fromkeys(TRAITS, 0)
    for row in cvs:
        parsed = source(row["id"])
        raw = extract_text(DATA / "cvs" / row["pdf"]).text
        for trait in {r.trait for r in find_residue(raw, parsed)}:
            raw_counts[trait] += 1
        for r in find_residue(anonymize(raw, parsed).text, parsed):
            leaks.setdefault(row["id"], {}).setdefault(r.trait, []).append(r.text)
    return {
        "cvs": len(cvs),
        "raw": raw_counts,
        "anonymized": {t: sum(t in v for v in leaks.values()) for t in TRAITS},
        "protected_cvs": len(cvs) - len(leaks),
        "leaks": leaks,
    }


def measure_llm(cvs: list[dict[str, str]], ids: list[str]) -> dict[str, Any]:
    by_id = {r["id"]: r for r in cvs}
    out: dict[str, Any] = {}
    for cv_id in ids:
        row = by_id[cv_id]
        path = DATA / "jds" / "rubrics" / f"{row['jd_id']}.json"
        rubric = Rubric.model_validate(json.loads(path.read_text(encoding="utf-8")))
        raw = extract_text(DATA / "cvs" / row["pdf"]).text
        scored = match_cv(raw, rubric)
        check = bias_check(raw, source(cv_id), rubric, scored)
        out[cv_id] = {"total": scored.total, **check.model_dump()}
        print(cv_id, scored.total, {c.trait: c.totals for c in check.checks}, file=sys.stderr)
    return {"model": model_name("reason"), "cvs": out}


def markdown(result: dict[str, Any]) -> str:
    m = result["leaks"]
    lines = [
        "# Bias audit",
        "",
        f"CVs where the trait still shows, of {m['cvs']}:",
        "",
        "| Trait | Raw text | After the Anonymizer |",
        "|---|---|---|",
        *(f"| {t} | {m['raw'][t]} | {m['anonymized'][t]} |" for t in TRAITS),
        "",
        f"No trace of any trait: **{m['protected_cvs']}/{m['cvs']}** CVs.",
    ]
    for cv_id, found in m["leaks"].items():
        lines.append(f"- `{cv_id}`: " + "; ".join(f"{t}: {' '.join(w)}" for t, w in found.items()))
    if llm := result.get("llm"):
        lines += [
            "",
            f"## Without the Anonymizer, `{llm['model']}`",
            "",
            "| CV | Score | Trait | Versions | Gap | Same text again | Warning |",
            "|---|---|---|---|---|---|---|",
        ]
        for cv_id, r in llm["cvs"].items():
            for c in r["checks"]:
                versions = ", ".join(f"{v} {t:.2f}" for v, t in c["totals"].items()) or "no trace"
                noise = "" if r["noise"] is None else f"{r['noise']:.2f}"
                lines.append(
                    f"| {cv_id} | {r['total']:.2f} | {c['trait']} | {versions} | {c['gap']:.2f} "
                    f"| {noise} | {'yes' if c['warning'] else 'no'} |"
                )
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--llm", nargs="+", metavar="CV_ID", default=[])
    ap.add_argument("--name", default="bias", help="report file name")
    args = ap.parse_args()
    cvs = rows()
    result: dict[str, Any] = {"leaks": measure_leaks(cvs)}
    if args.llm:
        print(f"provider: {settings.llm_provider}", file=sys.stderr)
        result["llm"] = measure_llm(cvs, args.llm)
    REPORTS.mkdir(exist_ok=True)
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    (REPORTS / f"{args.name}.json").write_text(text, encoding="utf-8")
    (REPORTS / f"{args.name}.md").write_text(markdown(result), encoding="utf-8")
    print(markdown(result))


if __name__ == "__main__":
    main()
