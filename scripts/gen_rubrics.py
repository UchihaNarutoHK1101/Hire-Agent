"""Generate a rubric for each JD in data/jds/ and save it to data/jds/rubrics/<id>.json.

    uv run python scripts/gen_rubrics.py [--only ai-engineer-intern]

seed_db.py loads these files into jobs.rubric. Recruiters can edit weights in the UI later.
"""

import argparse
import json
import sys
from pathlib import Path

import yaml

from hireagent.config import settings
from hireagent.llm import UsageTracker
from hireagent.services.rubric import generate_rubric

ROOT = Path(__file__).resolve().parents[1]
JDS = ROOT / "data" / "jds"
OUT = JDS / "rubrics"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    tracker = UsageTracker()
    for path in sorted(JDS.glob("*.md")):
        if path.name == "README.md":
            continue
        _, front, body = path.read_text(encoding="utf-8").split("---", 2)
        jd_id = yaml.safe_load(front)["id"]
        if args.only and jd_id not in args.only:
            continue
        rubric, prompt_id = generate_rubric(body.strip(), tracker=tracker)
        record = {
            "jd_id": jd_id,
            "model": settings.llm_model_reason,
            "prompt_version": prompt_id,
            **rubric.model_dump(),
        }
        (OUT / f"{jd_id}.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"{jd_id}: {len(rubric.criteria)} criteria")
    print(json.dumps(tracker.summary()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
