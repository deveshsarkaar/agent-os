"""Postgres-readiness: URL normalisation + the SQLite path still intact.

No live Postgres is touched; these tests pass on SQLite and only prove the
engine-URL handling a Postgres deployment will rely on.
"""
from sqlalchemy import inspect, text

from app.db import init_db, make_engine, normalize_database_url


def test_bare_postgres_urls_pin_psycopg_driver():
    assert normalize_database_url(
        "postgres://u:p@host:5432/agentos") == "postgresql+psycopg://u:p@host:5432/agentos"
    assert normalize_database_url(
        "postgresql://u:p@host/agentos") == "postgresql+psycopg://u:p@host/agentos"


def test_explicit_and_sqlite_urls_pass_through():
    assert normalize_database_url(
        "postgresql+psycopg://u:p@host/agentos") == "postgresql+psycopg://u:p@host/agentos"
    assert normalize_database_url("sqlite:///./agentos.db") == "sqlite:///./agentos.db"
    assert normalize_database_url("sqlite://") == "sqlite://"


def test_make_engine_sqlite_round_trip():
    engine = make_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT)"))
        conn.execute(text("INSERT INTO t (name) VALUES ('ok')"))
        assert conn.execute(text("SELECT name FROM t")).scalar() == "ok"
    engine.dispose()


def test_init_db_on_fresh_sqlite_creates_schema_without_deleting():
    engine = make_engine("sqlite://")
    init_db(bind_engine=engine)
    tables = set(inspect(engine).get_table_names())
    assert {"tenants", "users", "agents", "workflow_runs", "leads"} <= tables
    # Second run is a no-op for existing data (create_all + column checks).
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO tenants (slug, name, pack_key, created_at) "
            "VALUES ('keep', 'Keep', '', '2026-12-18 00:00:00')"))
    init_db(bind_engine=engine)
    with engine.connect() as conn:
        assert conn.execute(text(
            "SELECT name FROM tenants WHERE slug = 'keep'")).scalar() == "Keep"
    engine.dispose()
