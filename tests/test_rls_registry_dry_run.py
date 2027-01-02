"""2D: RLS/model registry audit + migration/cutover dry-run.

Counts are always recomputed from the live schema (Base.metadata /
RLS_TENANT_TABLES), never hard-coded, so a new tenant table that misses
RLS coverage or model registration fails here. No live Postgres and no
live migration: the cutover dry-run is SQLite->SQLite rehearsal only.
"""
import os
import subprocess
import sys

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import sessionmaker

from app.db import (
    PREDICATE_REQUIRED_TABLES,
    RLS_TENANT_TABLES,
    Base,
    TenantIsolationError,
    bind_tenant,
    init_db,
    make_engine,
    register_all_models,
    tenant_model_for,
    tenant_tables_in_metadata,
)
from app.migrations import cutover
from app.migrations.postgres_rls import (
    apply_statements,
    audit_coverage,
    dry_run_plan,
    rollback_statements,
)


def test_audit_every_tenant_table_rls_and_model_registered():
    audit = audit_coverage()
    tenant_tables = tenant_tables_in_metadata()
    assert audit["ok"] is True
    assert audit["missing_rls"] == []
    assert audit["extra_rls"] == []
    assert audit["without_model"] == []
    # Derived from live schema, not a frozen number.
    assert audit["tenant_tables"] == len(tenant_tables)
    assert audit["rls_tables"] == len(RLS_TENANT_TABLES)
    assert audit["metadata_tables"] == len(Base.metadata.tables)
    assert set(audit["model_registered"]) == set(tenant_tables)
    assert audit["model_registered_count"] == len(tenant_tables)
    assert set(audit["predicate_required"]) == set(PREDICATE_REQUIRED_TABLES)
    for name in tenant_tables:
        assert tenant_model_for(name) is not None


def test_migration_dry_run_plan_matches_current_schema():
    plan = dry_run_plan()
    assert plan["ok"] is True
    assert plan["tables"] == sorted(RLS_TENANT_TABLES)
    assert plan["statement_count"] == sum(
        len(apply_statements(t)) for t in RLS_TENANT_TABLES)
    assert plan["rollback_statement_count"] == sum(
        len(rollback_statements(t)) for t in RLS_TENANT_TABLES)
    for table, statements in plan["statements"].items():
        assert statements == apply_statements(table)


def test_registry_import_order_independent_in_fresh_process(tmp_path):
    """Only app.db imported first: register_all_models must still find
    every tenant table/model (previously init_db missed 11 of them)."""
    code = (
        "from app.db import (RLS_TENANT_TABLES, register_all_models,"
        " tenant_model_for, tenant_tables_in_metadata)\n"
        "register_all_models()\n"
        "tenant = tenant_tables_in_metadata()\n"
        "assert tenant == RLS_TENANT_TABLES, (tenant ^ RLS_TENANT_TABLES)\n"
        "assert all(tenant_model_for(t) is not None for t in tenant)\n"
        "print(len(tenant))\n"
    )
    env = dict(os.environ)
    env["DATABASE_URL"] = "sqlite:///%s" % (tmp_path / "fresh.db")
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True,
        env=env, cwd=os.getcwd(), timeout=120)
    assert result.returncode == 0, result.stderr
    assert int(result.stdout.strip()) == len(RLS_TENANT_TABLES)


def test_init_db_creates_every_metadata_table(tmp_path):
    register_all_models()
    engine = make_engine("sqlite:///%s" % (tmp_path / "init.db"))
    init_db(bind_engine=engine)
    assert set(inspect(engine).get_table_names()) == set(Base.metadata.tables)
    engine.dispose()


def _two_tenant_session():
    register_all_models()
    from app.leads import Lead
    from app.models import Tenant

    engine = create_engine("sqlite://")
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    tenant_a = Tenant(slug="audit-a", name="A")
    tenant_b = Tenant(slug="audit-b", name="B")
    db.add_all([tenant_a, tenant_b])
    db.flush()
    db.add_all([
        Lead(tenant_id=tenant_a.id, name="LA", phone="1", source="test"),
        Lead(tenant_id=tenant_b.id, name="LB", phone="2", source="test"),
    ])
    db.commit()
    return db, tenant_a.id, tenant_b.id


def test_bound_session_join_cannot_leak_other_tenant():
    """Regression: a join buried the leads table, the guard injected no
    predicate (model unregistered), and tenant B rows leaked on SQLite."""
    from app.leads import Lead
    from app.models import Tenant

    db, tenant_a, _tenant_b = _two_tenant_session()
    try:
        bind_tenant(db, tenant_a)
        joined = db.scalars(
            select(Lead).join(Tenant, Tenant.id == Lead.tenant_id)).all()
        assert [row.tenant_id for row in joined] == [tenant_a]
        plain = db.scalars(select(Lead)).all()
        assert [row.tenant_id for row in plain] == [tenant_a]
    finally:
        db.close()


def test_decision_tables_still_require_explicit_predicate():
    from app.decisions.store import DecisionPolicy

    db, tenant_a, _tenant_b = _two_tenant_session()
    try:
        bind_tenant(db, tenant_a)
        with pytest.raises(TenantIsolationError):
            db.scalars(select(DecisionPolicy)).all()
        rows = db.scalars(select(DecisionPolicy).where(
            DecisionPolicy.tenant_id == tenant_a)).all()
        assert rows == []
    finally:
        db.close()


def test_cutover_dry_run_current_schema_writes_nothing(tmp_path):
    register_all_models()
    source = make_engine("sqlite:///%s" % (tmp_path / "source.db"))
    dest = make_engine("sqlite:///%s" % (tmp_path / "dest.db"))
    Base.metadata.create_all(bind=source)
    Base.metadata.create_all(bind=dest)
    with source.begin() as conn:
        conn.execute(text(
            "INSERT INTO tenants (id, slug, name, pack_key, created_at) "
            "VALUES (1, 'acme', 'Acme', '', '2026-12-01 10:00:00')"))
        conn.execute(text(
            "INSERT INTO leads (id, tenant_id, name, phone, source, "
            "message, budget, status, status_changed_at, created_at) "
            "VALUES (1, 1, 'Lead A', '9000000001', 'web', '', NULL, "
            "'new', NULL, '2026-12-03 09:00:00')"))
    report = cutover.dry_run(source, dest)
    assert report.mode == "dry-run" and report.ok
    # Table set/count from the live schema, never hard-coded.
    assert {t.table for t in report.tables} == set(Base.metadata.tables)
    assert len(report.tables) == len(Base.metadata.tables)
    by_table = {t.table: t for t in report.tables}
    assert by_table["tenants"].source_rows == 1
    assert by_table["leads"].source_rows == 1
    assert all(t.dest_rows == 0 for t in report.tables)
    with dest.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM leads")).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM tenants")).scalar() == 0
    source.dispose()
    dest.dispose()
