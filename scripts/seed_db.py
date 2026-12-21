"""Seed jobs, candidates and applications from data/ (HA-10).

- jobs: one row per data/jds/*.md (title from frontmatter, full markdown as jd_text,
  status open); the rubric comes from data/jds/rubrics/<id>.json (scripts/gen_rubrics.py)
  when that file exists and the job has no rubric yet
- candidates: one row per PDF in data/cvs/manifest.csv, raw_text from services.pdf_text
  (column-aware, the same text the Guard sees)
  (structured parsing is the Parser node, HA-12)
- applications: candidate -> its JD from the manifest, stage "new"

Idempotent: jobs are matched by title, candidates by raw_file_url; existing rows are kept.

    uv run --package hireagent-api python scripts/seed_db.py [--reset]
"""

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass
from pathlib import Path

import yaml
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from hireagent.db.models import (
    Application,
    ApplicationStage,
    Candidate,
    Job,
    JobStatus,
)
from hireagent.services.pdf_text import extract_text

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


@dataclass
class SeedResult:
    jobs_created: int = 0
    candidates_created: int = 0
    applications_created: int = 0


def read_jd(path: Path) -> tuple[dict[str, str], str]:
    """Return (frontmatter, full markdown text)."""
    text = path.read_text(encoding="utf-8")
    meta: dict[str, str] = {}
    if text.startswith("---"):
        _, front, _ = text.split("---", 2)
        meta = yaml.safe_load(front) or {}
    return meta, text


def pdf_text(path: Path) -> str:
    return extract_text(path).text


def seed(session: Session, data_dir: Path = DATA_DIR) -> SeedResult:
    result = SeedResult()

    jobs: dict[str, Job] = {}
    for path in sorted((data_dir / "jds").glob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        meta, text = read_jd(path)
        title = meta.get("title", path.stem)
        job = session.scalar(select(Job).where(Job.title == title))
        if job is None:
            job = Job(title=title, jd_text=text, rubric=[], status=JobStatus.OPEN)
            session.add(job)
            result.jobs_created += 1
        jd_id = meta.get("id", path.stem)
        rubric_file = data_dir / "jds" / "rubrics" / f"{jd_id}.json"
        if not job.rubric and rubric_file.exists():
            job.rubric = json.loads(rubric_file.read_text(encoding="utf-8"))["criteria"]
        jobs[jd_id] = job
    session.flush()

    with (data_dir / "cvs" / "manifest.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        file_url = f"data/cvs/{row['pdf']}"
        candidate = session.scalar(select(Candidate).where(Candidate.raw_file_url == file_url))
        if candidate is None:
            candidate = Candidate(
                raw_file_url=file_url, raw_text=pdf_text(data_dir / "cvs" / row["pdf"])
            )
            session.add(candidate)
            session.flush()
            result.candidates_created += 1
        job = jobs[row["jd_id"]]
        exists = session.scalar(
            select(Application).where(
                Application.job_id == job.id, Application.candidate_id == candidate.id
            )
        )
        if exists is None:
            session.add(
                Application(job_id=job.id, candidate_id=candidate.id, stage=ApplicationStage.NEW)
            )
            result.applications_created += 1
    session.commit()
    return result


def reset(session: Session) -> None:
    """Delete seeded jobs/candidates (applications cascade). audit_logs is never touched."""
    session.execute(delete(Job))
    session.execute(delete(Candidate))
    session.commit()


def main() -> None:
    from hireagent.db.session import SessionLocal

    parser = argparse.ArgumentParser(description="Seed the DB from data/ (HA-10)")
    parser.add_argument("--reset", action="store_true", help="delete jobs and candidates first")
    args = parser.parse_args()
    with SessionLocal() as session:
        if args.reset:
            reset(session)
        r = seed(session)
    print(
        f"jobs +{r.jobs_created}, candidates +{r.candidates_created}, "
        f"applications +{r.applications_created}"
    )


if __name__ == "__main__":
    main()
