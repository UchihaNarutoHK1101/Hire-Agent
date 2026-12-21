"""Alembic upgrade/downgrade against a real Postgres + pgvector."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from tests.test_models import EXPECTED_TABLES

API_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture
def alembic_cfg(pg_engine: Engine) -> Iterator[Config]:
    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", pg_engine.url.render_as_string(hide_password=False))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    # The schema is new: pooled connections would keep prepared plans for the old tables
    # ("cached plan must not change result type").
    from hireagent.db.session import engine as app_engine

    pg_engine.dispose()
    app_engine.dispose()
    yield cfg
    command.downgrade(cfg, "base")


def test_upgrade_creates_tables(alembic_cfg: Config, pg_engine: Engine) -> None:
    tables = set(inspect(pg_engine).get_table_names())
    assert tables >= EXPECTED_TABLES


def test_models_match_migration(alembic_cfg: Config, pg_engine: Engine) -> None:
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from hireagent.db.models import Base, include_object

    with pg_engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"include_object": include_object})
        diff = compare_metadata(ctx, Base.metadata)
    assert diff == []


def test_audit_logs_append_only(alembic_cfg: Config, pg_engine: Engine) -> None:
    with pg_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO audit_logs (actor, action, entity) VALUES ('test', 'insert', 'x')")
        )
    for stmt in ("UPDATE audit_logs SET action = 'edited'", "DELETE FROM audit_logs"):
        with pytest.raises(DBAPIError, match="append-only"), pg_engine.begin() as conn:
            conn.execute(text(stmt))


def test_downgrade_removes_tables(alembic_cfg: Config, pg_engine: Engine) -> None:
    command.downgrade(alembic_cfg, "base")
    assert not EXPECTED_TABLES & set(inspect(pg_engine).get_table_names())
    command.upgrade(alembic_cfg, "head")
