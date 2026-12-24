"""Run the Parser on the sample CVs with the configured model and report the HA-12 milestone.

    uv run python scripts/parse_cvs.py            # 30 normal CVs
    uv run python scripts/parse_cvs.py --all      # plus the 20 attack CVs

Needs the model from .env (default: Ollama qwen3.5:9b, `ollama pull qwen3.5:9b`).
Writes each ParsedCV to data/cvs/.cache/parsed/<id>.json (git-ignored).
"""

import argparse
import csv
import json
import sys
import time
from pathlib import Path

from hireagent.config import settings
from hireagent.graph.nodes.parser import load_cv_text, parse_cv
from hireagent.llm import LLMOutputError, UsageTracker

ROOT = Path(__file__).resolve().parents[1]
CVS = ROOT / "data" / "cvs"
OUT = CVS / ".cache" / "parsed"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--all", action="store_true", help="include attack CVs")
    ap.add_argument("--only", nargs="*", help="CV ids to parse")
    args = ap.parse_args()

    rows = list(csv.DictReader((CVS / "manifest.csv").open(encoding="utf-8")))
    if not args.all:
        rows = [r for r in rows if not r["attack_type"]]
    if args.only:
        rows = [r for r in rows if r["id"] in set(args.only)]
    OUT.mkdir(parents=True, exist_ok=True)

    print(f"provider={settings.llm_provider} model={settings.llm_model_parse} cvs={len(rows)}")
    tracker = UsageTracker()
    failures: list[str] = []
    for row in rows:
        start = time.perf_counter()
        try:
            extracted, method = load_cv_text(CVS / row["pdf"], tracker=tracker)
            result = parse_cv(extracted.visible_text, tracker=tracker)
        except LLMOutputError as exc:
            failures.append(row["id"])
            print(f"FAIL {row['id']}: {exc}")
            continue
        out = result.output
        (OUT / f"{row['id']}.json").write_text(out.model_dump_json(indent=2), encoding="utf-8")
        print(
            f"ok   {row['id']:<11} {method:<10} {time.perf_counter() - start:5.1f}s "
            f"skills={len(out.skills):<3} exp={len(out.experiences)} "
            f"yoe={out.years_of_experience}"
        )
    summary = tracker.summary()
    valid = len(rows) - len(failures)
    print(json.dumps({"valid": f"{valid}/{len(rows)}", "failures": failures, **summary}, indent=2))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
