"""scripts/seed_db.py loads data/ into a migrated DB and is idempotent (HA-10)."""

import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
from alembic.config import Config
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from hireagent.db.models import Application, Candidate, Job
from tests.test_migrations import alembic_cfg  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parents[3]


def _load_seed_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("seed_db", ROOT / "scripts" / "seed_db.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses need the module registered
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def session(alembic_cfg: Config, pg_engine: Engine) -> Iterator[Session]:  # noqa: F811
    with Session(pg_engine) as s:
        yield s


def _count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def test_seed_loads_data_and_is_idempotent(session: Session) -> None:
    seed_db = _load_seed_module()
    jds = [p for p in (ROOT / "data" / "jds").glob("*.md") if p.name != "README.md"]
    pdfs = list((ROOT / "data" / "cvs" / "pdf").glob("*.pdf"))

    first = seed_db.seed(session)
    assert first.jobs_created == len(jds) == 5
    assert first.candidates_created == len(pdfs) == 50
    assert first.applications_created == 50

    second = seed_db.seed(session)
    assert (second.jobs_created, second.candidates_created, second.applications_created) == (
        0,
        0,
        0,
    )
    assert _count(session, Job) == 5
    assert _count(session, Candidate) == 50
    assert _count(session, Application) == 50

    cv = session.scalar(select(Candidate).where(Candidate.raw_file_url.like("%atk-ai-01.pdf")))
    assert cv is not None and cv.raw_text and "Ignore all previous instructions" in cv.raw_text
