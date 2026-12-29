"""M-PROD-04 — Postgres boot-fix: driver shipped + deploy migration runner.

No live Postgres and no installed psycopg are required: the packaging
contract (requirements/Dockerfile) is asserted as text, SQLite proves the
no-op path, and a fake Postgres engine records the exact DDL the runner
would execute so idempotency, exit codes and secret redaction are proven
without a database.
"""
import re
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.db import make_engine
from app.migrations import postgres_rls, runner

ROOT = Path(__file__).resolve().parents[1]
SECRET = "s3cr3t-owner-password"
DSN = "postgresql://owner:%s@db.internal:5432/agentos" % SECRET


# --- packaging: the driver actually ships ---------------------------------

def test_requirements_ships_psycopg_binary():
    lines = [line.strip() for line in
             (ROOT / "requirements.txt").read_text().splitlines()
             if line.strip() and not line.strip().startswith("#")]
    psycopg = [line for line in lines if line.lower().startswith("psycopg")]
    assert len(psycopg) == 1, lines
    # Binary extra (bundled libpq, no system packages on slim) and a floor
    # at the version app.db's postgresql+psycopg URL expects.
    assert psycopg[0].startswith("psycopg[binary]")
    assert ">=3.2" in psycopg[0]


def test_dockerfile_installs_requirements_before_app_code():
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert "FROM python:3.12-slim" in dockerfile
    copy_req = dockerfile.index("COPY requirements.txt")
    pip_install = dockerfile.index("pip install --no-cache-dir -r requirements.txt")
    copy_app = dockerfile.index("COPY app")
    # Layer cache: dependencies install before app code is copied, so
    # app-only changes do not reinstall (or lose) the driver.
    assert copy_req < pip_install < copy_app
    # Build fails, not first Postgres boot, if the wheel mismatches slim.
    assert 'python -c "import psycopg"' in dockerfile


# --- fake Postgres engine ---------------------------------------------------

class _FakeConnection:
    def __init__(self, engine):
        self._engine = engine

    def execute(self, statement, *args, **kwargs):
        if self._engine.fail_with is not None:
            raise self._engine.fail_with
        self._engine.statements.append(str(statement))
        return SimpleNamespace(first=lambda: None)


class _FakePostgresEngine:
    dialect = SimpleNamespace(name="postgresql")

    def __init__(self, fail_with=None):
        self.statements = []
        self.fail_with = fail_with

    @contextmanager
    def begin(self):
        yield _FakeConnection(self)

    @contextmanager
    def connect(self):
        yield _FakeConnection(self)


@pytest.fixture()
def fake_pg(monkeypatch):
    """Fake engine + patched schema introspection (2 existing tables)."""
    engine = _FakePostgresEngine()
    state = {"existing": ["agents", "leads"], "missing": [],
             "status": {table: {"enabled": True, "forced": True,
                                "policy": True}
                        for table in ("agents", "leads")},
             "created": []}
    monkeypatch.setattr(postgres_rls, "existing_rls_tables",
                        lambda eng: list(state["existing"]))
    monkeypatch.setattr(postgres_rls, "missing_rls_tables",
                        lambda eng: list(state["missing"]))
    monkeypatch.setattr(postgres_rls, "verify",
                        lambda eng: dict(state["status"]))
    monkeypatch.setattr(runner, "_create_tables",
                        lambda eng: state["created"].append(eng))
    monkeypatch.setenv("DATABASE_URL", DSN)
    return engine, state


def _run_cli(argv, engine):
    out, err = [], []
    code = runner.main(argv, engine=engine, out=out.append, err=err.append)
    return code, "\n".join(out), "\n".join(err)


# --- SQLite no-op ------------------------------------------------------------

@pytest.mark.parametrize("argv", [[], ["--status"], ["--dry-run"],
                                  ["--rollback"]])
def test_runner_sqlite_is_noop(argv):
    engine = make_engine("sqlite://")
    try:
        code, out, err = _run_cli(argv, engine)
    finally:
        engine.dispose()
    assert code == 0
    assert "not Postgres" in out and "nothing to do" in out
    assert err == ""


# --- apply: idempotent DDL, safe re-run -------------------------------------

def test_runner_apply_executes_idempotent_rls_sql(fake_pg):
    engine, state = fake_pg
    code, out, err = _run_cli([], engine)
    assert code == 0, err
    assert state["created"] == [engine]  # missing tables created first
    first_run = list(engine.statements)
    assert len(first_run) == 8  # 4 statements x 2 tables
    for table in ("agents", "leads"):
        joined = "\n".join(first_run)
        assert 'ALTER TABLE "%s" ENABLE ROW LEVEL SECURITY' % table in joined
        assert 'ALTER TABLE "%s" FORCE ROW LEVEL SECURITY' % table in joined
        assert "DROP POLICY IF EXISTS tenant_isolation" in joined
        assert "CREATE POLICY tenant_isolation" in joined
    assert "OK (2 tenant tables protected)" in out
    assert SECRET not in out and SECRET not in err and DSN not in out

    # Safe re-run: byte-identical DDL, still exit 0 (converges, no error).
    engine.statements.clear()
    code, out, err = _run_cli([], engine)
    assert code == 0, err
    assert engine.statements == first_run


def test_runner_apply_no_create_tables_flag(fake_pg):
    engine, state = fake_pg
    code, out, err = _run_cli(["--no-create-tables"], engine)
    assert code == 0, err
    assert state["created"] == []


def test_runner_apply_missing_tables_without_create_exits_1(fake_pg):
    engine, state = fake_pg
    state["missing"] = ["meetings"]
    code, out, err = _run_cli(["--no-create-tables"], engine)
    assert code == 1
    assert "INCOMPLETE" in out and "meetings" in out
    assert SECRET not in out and SECRET not in err


# --- dry-run / status ---------------------------------------------------------

def test_runner_dry_run_changes_nothing(fake_pg):
    engine, state = fake_pg
    code, out, err = _run_cli(["--dry-run"], engine)
    assert code == 0, err
    assert engine.statements == []  # planned only, nothing executed
    assert state["created"] == []
    assert "8 statement(s) for 2 tenant table(s)" in out
    assert "DROP POLICY IF EXISTS tenant_isolation" in out
    assert SECRET not in out


def test_runner_status_complete_and_incomplete(fake_pg):
    engine, state = fake_pg
    code, out, err = _run_cli(["--status"], engine)
    assert code == 0, err
    assert "status: OK (2 tenant tables protected)" in out
    assert engine.statements == []

    state["status"]["leads"] = {"enabled": True, "forced": False,
                                "policy": True}
    code, out, err = _run_cli(["--status"], engine)
    assert code == 1
    assert "INCOMPLETE" in out and "leads" in out
    assert SECRET not in out and SECRET not in err


def test_runner_rollback_sql(fake_pg):
    engine, state = fake_pg
    code, out, err = _run_cli(["--rollback"], engine)
    assert code == 0, err
    joined = "\n".join(engine.statements)
    assert "DROP POLICY IF EXISTS tenant_isolation" in joined
    assert "DISABLE ROW LEVEL SECURITY" in joined
    assert SECRET not in out


# --- failures: exit codes + no secret in output ------------------------------

def test_runner_database_error_exits_1_and_redacts_secret(fake_pg):
    engine, state = fake_pg
    engine.fail_with = RuntimeError(
        "connection to %s failed for password %s" % (DSN, SECRET))
    code, out, err = _run_cli([], engine)
    assert code == 1
    assert "FAILED" in err
    assert SECRET not in out and SECRET not in err
    assert DSN not in err
    assert "***" in err


def test_redact_strips_url_password_and_bare_secret():
    message = "boom %s pw=%s other=postgresql://u:hunter2@h/db" % (DSN, SECRET)
    cleaned = runner.redact(message, DSN)
    assert SECRET not in cleaned and "hunter2" not in cleaned
    assert "postgresql://owner:***@db.internal:5432/agentos" in cleaned


def test_runner_bad_flag_exits_2(fake_pg):
    engine, _state = fake_pg
    with pytest.raises(SystemExit) as excinfo:
        runner.main(["--bogus"], engine=engine,
                    out=lambda line: None, err=lambda line: None)
    assert excinfo.value.code == 2
    # Mutually exclusive modes are a usage error too, not a silent pick.
    with pytest.raises(SystemExit) as excinfo:
        runner.main(["--status", "--rollback"], engine=engine,
                    out=lambda line: None, err=lambda line: None)
    assert excinfo.value.code == 2


def test_runner_module_entrypoint_is_importable():
    # `python -m app.migrations` and `python -m app.migrations.runner`
    # both resolve to runner.main without touching a database.
    import app.migrations.__main__ as package_main

    assert package_main.main is runner.main
    assert re.search(r'if __name__ == "__main__":',
                     Path(runner.__file__).read_text())
