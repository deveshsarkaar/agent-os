"""Batch 2 M1 — SQLite->Postgres cutover, RLS coverage, backup drill.

Everything here runs without a live Postgres: the copy engine is
backend-generic, so SQLite->SQLite proves ordering, coercion, checksum
verification and every refusal path; the backup drill is proven with a
fake command runner. One live test at the bottom runs only when
TEST_POSTGRES_URL points at a throwaway *empty* Postgres database.
"""
import importlib.util
import os
import pathlib

import pytest
from sqlalchemy import inspect, text

from app.db import RLS_TENANT_TABLES, Base, _desired_rls_context, make_engine
from app.migrations import cutover
from app.migrations.cutover import CutoverError
from app.migrations.postgres_rls import apply_statements, policy_allows

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_drill():
    spec = importlib.util.spec_from_file_location(
        "backup_restore_drill", ROOT / "deploy" / "backup_restore_drill.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


drill = _load_drill()


def _source_engine(tmp_path, name="source.db"):
    cutover._register_all_models()
    engine = make_engine("sqlite:///%s" % (tmp_path / name))
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        # Raw inserts with legacy SQLite shapes: naive datetime text,
        # 0/1 booleans -- exactly what a real pilot file contains.
        conn.execute(text(
            "INSERT INTO tenants (id, slug, name, pack_key, created_at) VALUES "
            "(1, 'acme', 'Acme', '', '2026-12-01 10:00:00'), "
            "(2, 'beta', 'Beta', 'real_estate', '2026-12-02 11:30:00')"))
        conn.execute(text(
            "INSERT INTO users (id, email, name, password_hash, created_at) "
            "VALUES (1, 'a@example.com', 'A', 'hash', '2026-12-01 10:05:00')"))
        conn.execute(text(
            "INSERT INTO memberships (id, tenant_id, user_id, role) "
            "VALUES (1, 1, 1, 'owner')"))
        conn.execute(text(
            "INSERT INTO agents (id, tenant_id, name, department, role, skills,"
            " status, current_task, gender, voice, created_at) VALUES "
            "(1, 1, 'Agent A', 'sales', '', '', 'idle', 'Waiting', '', '',"
            " '2026-12-01 10:10:00'), "
            "(2, 2, 'Agent B', 'sales', '', '', 'idle', 'Waiting', '', '',"
            " '2026-12-02 11:35:00')"))
        conn.execute(text(
            "INSERT INTO leads (id, tenant_id, name, phone, source, message,"
            " budget, status, status_changed_at, created_at) VALUES "
            "(1, 1, 'Lead A', '9000000001', 'web', '', NULL, 'new', NULL,"
            " '2026-12-03 09:00:00'), "
            "(2, 2, 'Lead B', '9000000002', 'web', 'hi', 500000, 'new', NULL,"
            " '2026-12-03 09:05:00')"))
        conn.execute(text(
            "INSERT INTO decision_policies (id, tenant_id, decision_type,"
            " provider, threshold, enabled, updated_at) VALUES "
            "(1, 1, 'lead_intent', 'auto', 0.7, 1, '2026-12-03 09:10:00'), "
            "(2, 2, 'lead_intent', 'auto', 0.5, 0, '2026-12-03 09:10:00')"))
        conn.execute(text(
            "INSERT INTO rate_limit_buckets (bucket_key, window_start, count)"
            " VALUES ('k1', 100, 3)"))
    return engine


def _dest_engine(tmp_path, create=True, name="dest.db"):
    cutover._register_all_models()
    engine = make_engine("sqlite:///%s" % (tmp_path / name))
    if create:
        Base.metadata.create_all(bind=engine)
    return engine


def _counts(engine):
    with engine.connect() as conn:
        return {name: conn.execute(
            text('SELECT count(*) FROM "%s"' % name)).scalar()
            for name in inspect(engine).get_table_names()}


# ---------------------------------------------------------------- cutover

def test_copy_all_tables_with_counts_and_checksums(tmp_path):
    source, dest = _source_engine(tmp_path), _dest_engine(tmp_path)
    report = cutover.copy(source, dest)
    assert report.ok
    by_table = {t.table: t for t in report.tables}
    # Count recomputed from the live schema, never hard-coded: a new
    # model table must be copied (and counted) automatically.
    cutover._register_all_models()
    assert len(report.tables) == len(Base.metadata.tables)
    assert {t.table for t in report.tables} == set(Base.metadata.tables)
    assert by_table["tenants"].copied_rows == 2
    assert by_table["leads"].copied_rows == 2
    assert by_table["rate_limit_buckets"].copied_rows == 1  # non-tenant too
    for entry in report.tables:
        assert entry.match is True
        assert entry.source_checksum == entry.dest_checksum
        assert entry.copied_rows == entry.source_rows == entry.dest_rows
    # Data really landed, tenant separation intact.
    with dest.connect() as conn:
        assert conn.execute(text(
            "SELECT name FROM leads WHERE tenant_id = 2")).scalar() == "Lead B"
        assert conn.execute(text(
            "SELECT enabled FROM decision_policies WHERE tenant_id = 2")
        ).scalar() in (0, False)
    assert cutover.verify(source, dest).ok
    source.dispose(); dest.dispose()


def test_copy_order_is_parent_first():
    names = [t.name for t in cutover.ordered_tables()]
    assert names.index("tenants") < names.index("memberships")
    assert names.index("users") < names.index("memberships")
    assert names.index("leads") < names.index("site_visits")
    assert names.index("workflow_runs") < names.index("task_runs")


def test_dry_run_writes_nothing(tmp_path):
    source, dest = _source_engine(tmp_path), _dest_engine(tmp_path)
    report = cutover.dry_run(source, dest)
    assert report.mode == "dry-run" and report.ok
    assert sum(t.source_rows for t in report.tables) == 11
    assert all(t.dest_rows == 0 for t in report.tables)
    assert all(count == 0 for count in _counts(dest).values())
    source.dispose(); dest.dispose()


def test_copy_refuses_nonempty_destination(tmp_path):
    source, dest = _source_engine(tmp_path), _dest_engine(tmp_path)
    with dest.begin() as conn:
        conn.execute(text(
            "INSERT INTO tenants (id, slug, name, pack_key, created_at) "
            "VALUES (9, 'x', 'X', '', '2026-01-01 00:00:00')"))
    with pytest.raises(CutoverError, match="not empty"):
        cutover.copy(source, dest)
    assert _counts(dest)["tenants"] == 1  # untouched, never merged/deleted
    source.dispose(); dest.dispose()


def test_copy_refuses_missing_destination_tables(tmp_path):
    source = _source_engine(tmp_path)
    dest = _dest_engine(tmp_path, create=False)
    with pytest.raises(CutoverError, match="missing table"):
        cutover.copy(source, dest)
    # --create-schema path creates them and copies.
    report = cutover.copy(source, dest, create_schema=True)
    assert report.ok and _counts(dest)["leads"] == 2
    source.dispose(); dest.dispose()


def test_unknown_source_table_and_column_refused(tmp_path):
    source, dest = _source_engine(tmp_path), _dest_engine(tmp_path)
    with source.begin() as conn:
        conn.execute(text("CREATE TABLE mystery (id INTEGER, payload TEXT)"))
        conn.execute(text("INSERT INTO mystery VALUES (1, 'keep me')"))
    report = cutover.dry_run(source, dest)
    assert report.unknown_source_tables == ["mystery"]
    with pytest.raises(CutoverError, match="mystery"):
        cutover.copy(source, dest)
    assert all(count == 0 for count in _counts(dest).values())
    # Explicit override copies the known tables, reports the dropped one.
    report = cutover.copy(source, dest, allow_unknown=True)
    assert report.ok and report.unknown_source_tables == ["mystery"]
    source.dispose(); dest.dispose()


def test_old_source_missing_table_and_column(tmp_path):
    """A pilot file predating leads/pack_key copies as empty/default."""
    cutover._register_all_models()
    source = make_engine("sqlite:///%s" % (tmp_path / "old.db"))
    tables = [t for t in Base.metadata.sorted_tables
              if t.name not in ("leads", "tenants")]
    Base.metadata.create_all(bind=source, tables=tables)
    with source.begin() as conn:  # pre-pack_key tenants shape
        conn.execute(text(
            "CREATE TABLE tenants (id INTEGER PRIMARY KEY, slug VARCHAR(64),"
            " name VARCHAR(200), created_at DATETIME)"))
    with source.begin() as conn:
        conn.execute(text(
            "INSERT INTO tenants (id, slug, name, created_at) "
            "VALUES (1, 'old', 'Old', '2026-01-01 00:00:00')"))
    dest = _dest_engine(tmp_path)
    report = cutover.copy(source, dest)
    assert report.ok
    by_table = {t.table: t for t in report.tables}
    assert by_table["leads"].source_missing is True
    assert "pack_key" in by_table["tenants"].missing_source_columns
    with dest.connect() as conn:
        assert conn.execute(text(
            "SELECT pack_key FROM tenants WHERE id = 1")).scalar() == ""
    source.dispose(); dest.dispose()


def test_verify_detects_tampered_destination(tmp_path):
    source, dest = _source_engine(tmp_path), _dest_engine(tmp_path)
    assert cutover.copy(source, dest).ok
    with dest.begin() as conn:
        conn.execute(text("UPDATE leads SET name = 'Changed' WHERE id = 1"))
    report = cutover.verify(source, dest)
    assert not report.ok
    leads = {t.table: t for t in report.tables}["leads"]
    assert leads.match is False
    assert leads.source_rows == leads.dest_rows  # count same, checksum caught it
    assert leads.source_checksum != leads.dest_checksum
    source.dispose(); dest.dispose()


def test_cli_dry_run_default_and_execute(tmp_path):
    source = _source_engine(tmp_path)
    source.dispose()
    src_url = "sqlite:///%s" % (tmp_path / "source.db")
    dst_url = "sqlite:///%s" % (tmp_path / "dest.db")
    lines = []
    # SQLite destination refused without the rehearsal flag.
    assert cutover.main(["--source-url", src_url, "--dest-url", dst_url],
                        out=lines.append, err=lines.append) == 1
    # Default mode is dry-run even with the flag: dest file gets no tables.
    assert cutover.main(["--source-url", src_url, "--dest-url", dst_url,
                         "--allow-sqlite-destination"],
                        out=lines.append, err=lines.append) == 0
    assert any("dry-run: nothing written" in line for line in lines)
    dest = make_engine(dst_url)
    assert inspect(dest).get_table_names() == []
    dest.dispose()
    # Execute with schema creation copies and verifies.
    assert cutover.main(["--source-url", src_url, "--dest-url", dst_url,
                         "--allow-sqlite-destination", "--create-schema",
                         "--execute"], out=lines.append,
                        err=lines.append) == 0
    dest = make_engine(dst_url)
    assert _counts(dest)["leads"] == 2
    dest.dispose()
    # Verify-only agrees; a second execute refuses (destination not empty).
    assert cutover.main(["--source-url", src_url, "--dest-url", dst_url,
                         "--allow-sqlite-destination", "--verify-only"],
                        out=lines.append, err=lines.append) == 0
    assert cutover.main(["--source-url", src_url, "--dest-url", dst_url,
                         "--allow-sqlite-destination", "--execute"],
                        out=lines.append, err=lines.append) == 1


def test_cli_never_prints_destination_password(tmp_path):
    source = _source_engine(tmp_path)
    source.dispose()
    lines = []
    code = cutover.main(
        ["--source-url", "sqlite:///%s" % (tmp_path / "source.db"),
         "--dest-url", "postgresql://owner:s3cret-pw@127.0.0.1:1/agentos",
         "--execute"], out=lines.append, err=lines.append)
    assert code == 1  # connection refused, reported cleanly
    assert not any("s3cret-pw" in line for line in lines)


# ------------------------------------------------- RLS coverage + context

def test_rls_covers_every_tenant_table_and_only_those():
    cutover._register_all_models()
    tenant_tables = {name for name, table in Base.metadata.tables.items()
                     if "tenant_id" in table.c}
    assert tenant_tables == set(RLS_TENANT_TABLES)
    # Live-schema count, not a hard-coded number.
    assert len(RLS_TENANT_TABLES) == len(tenant_tables)
    assert {"mcp_servers", "mcp_tool_permissions"} <= tenant_tables
    # Global tables deliberately carry no tenant policy.
    for global_table in ("tenants", "users", "rate_limit_buckets",
                         "revoked_tokens", "industries", "tools"):
        assert global_table not in RLS_TENANT_TABLES
    for table in sorted(RLS_TENANT_TABLES):
        joined = "\n".join(apply_statements(table))
        assert "FORCE ROW LEVEL SECURITY" in joined
        assert "app.tenant_id" in joined and "app.system" in joined
        # Predicate semantics per table: own tenant yes, other/missing no.
        assert policy_allows(7, "7", "0") is True
        assert policy_allows(8, "7", "0") is False
        assert policy_allows(7, "", "0") is False


def test_tenant_context_wiring_states():
    """SET LOCAL wiring inputs: bound/guard/system map to deny-safe values.

    The actual set_config(..., true) push is dialect-checked in app.db
    (after_begin + bind_tenant); here we pin the state machine it reads.
    """
    class FakeSession:
        def __init__(self):
            self.info = {}

    session = FakeSession()
    assert _desired_rls_context(session) == ("", "1")       # system
    session.info["tenant_guard"] = True
    assert _desired_rls_context(session) == ("", "0")       # guard: deny
    session.info["tenant_id"] = 42
    assert _desired_rls_context(session) == ("42", "0")     # bound tenant


# ------------------------------------------------------- backup drill

SRC = "postgresql://owner:s3cret-pw@db.internal:5432/agentos"
SCRATCH = "postgresql://owner:s3cret-pw@db.internal:5432/agentos_drill"


def test_drill_commands_keep_password_out_of_argv():
    source, scratch = drill.parse_pg_url(SRC), drill.parse_pg_url(SCRATCH)
    steps = drill.plan("drill", source, scratch, "/backups/agentos.dump")
    labels = [label for label, _argv, _env in steps]
    assert labels == ["backup", "list-archive", "restore",
                      "verify", "verify", "verify"]
    for _label, argv, env in steps:
        assert not any("s3cret-pw" in arg for arg in argv)
        assert env.get("PGPASSWORD") == "s3cret-pw"
    backup_argv = steps[0][1]
    assert backup_argv[0] == "pg_dump" and "-Fc" in backup_argv
    restore_argv = steps[2][1]
    assert restore_argv[0] == "pg_restore"
    assert "--exit-on-error" in restore_argv and "--clean" in restore_argv
    assert "agentos_drill" in restore_argv


def test_drill_dry_run_executes_nothing(tmp_path):
    calls = []
    lines = []
    code = drill.run("drill", source_url=SRC, scratch_url=SCRATCH,
                     backup_file=str(tmp_path / "a.dump"), execute=False,
                     runner=lambda argv, env: calls.append(argv) or (0, "", ""),
                     out=lines.append)
    assert code == 0 and calls == []
    assert any("dry-run" in line for line in lines)
    assert not any("s3cret-pw" in line for line in lines)


def test_drill_execute_with_fake_runner(tmp_path):
    backup_file = str(tmp_path / "agentos.dump")
    seen = []

    def fake_runner(argv, env):
        seen.append(argv[0])
        if argv[0] == "pg_dump":
            pathlib.Path(backup_file).write_bytes(b"fake-archive")
            return 0, "", ""
        if argv[0] == "pg_restore" and "--list" in argv:
            return 0, "; header\n1; 0 0 TABLE public tenants owner\n", ""
        if argv[0] == "psql":
            return 0, "31\n", ""
        return 0, "", ""

    lines = []
    code = drill.run("drill", source_url=SRC, scratch_url=SCRATCH,
                     backup_file=backup_file, execute=True,
                     runner=fake_runner, out=lines.append)
    assert code == 0
    assert seen == ["pg_dump", "pg_restore", "pg_restore",
                    "psql", "psql", "psql"]
    assert os.path.exists(backup_file + ".sha256")
    assert drill.verify_sidecar(backup_file)
    assert any("drill drill: OK" in line for line in lines)


def test_drill_refuses_restore_over_source(tmp_path):
    with pytest.raises(drill.DrillError, match="overwrite live data"):
        drill.run("drill", source_url=SRC, scratch_url=SRC,
                  backup_file=str(tmp_path / "a.dump"), execute=True,
                  runner=lambda argv, env: (0, "", ""), out=lambda s: None)


def test_restore_refuses_corrupt_backup(tmp_path):
    backup_file = tmp_path / "agentos.dump"
    backup_file.write_bytes(b"original")
    drill.write_sidecar(str(backup_file))
    backup_file.write_bytes(b"tampered")
    with pytest.raises(drill.DrillError, match="checksum mismatch"):
        drill.run("restore", scratch_url=SCRATCH,
                  backup_file=str(backup_file), execute=True,
                  runner=lambda argv, env: (0, "", ""), out=lambda s: None)


def test_drill_failure_stops_and_redacts(tmp_path):
    def failing(argv, env):
        return 1, "", "connection to postgresql://owner:s3cret-pw@h/db failed"

    with pytest.raises(drill.DrillError) as excinfo:
        drill.run("backup", source_url=SRC,
                  backup_file=str(tmp_path / "a.dump"), execute=True,
                  runner=failing, out=lambda s: None)
    assert "s3cret-pw" not in str(excinfo.value)


# ------------------------------------------------------------------- live

@pytest.mark.skipif(
    not os.environ.get("TEST_POSTGRES_URL"),
    reason="live Postgres not available; set TEST_POSTGRES_URL to a "
           "throwaway EMPTY database to run the real cutover")
def test_live_postgres_cutover(tmp_path):
    source = _source_engine(tmp_path)
    dest = make_engine(os.environ["TEST_POSTGRES_URL"])
    assert dest.dialect.name == "postgresql"
    report = cutover.copy(source, dest, create_schema=True, apply_rls=True)
    assert report.ok
    assert report.sequences_reset  # identity sequences advanced
    assert cutover.verify(source, dest).ok
    # Bare connection (no RLS context) sees no tenant rows.
    with dest.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM leads")).scalar() == 0
    source.dispose(); dest.dispose()
