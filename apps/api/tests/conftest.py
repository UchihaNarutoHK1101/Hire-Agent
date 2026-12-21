"""Shared fixtures. DB tests need Postgres + pgvector at DATABASE_URL (CI service or `make up`)."""

import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from hireagent.config import settings


@pytest.fixture(scope="session")
def pg_engine() -> Engine:
    engine = create_engine(os.environ.get("DATABASE_URL", settings.database_url))
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("Postgres not reachable at DATABASE_URL")
    return engine
