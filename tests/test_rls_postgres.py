"""M-PROD-03 — Postgres RLS: policy coverage, predicate semantics, context.

No live Postgres is required: the SQL generation and the predicate mirror
are tested directly, SQLite proves the no-op/default path, and the session
context state machine is exercised on SQLite (where applying it is a
dialect-checked no-op). A real cross-tenant check against Postgres runs
only when TEST_POSTGRES_URL points at a throwaway database.
"""
import os

import pytest
from sqlalchemy import select, text

from app.db import (
    RLS_TENANT_TABLES,
    TENANT_TABLES,
    Base,
    SessionLocal,
    _desired_rls_context,
    bind_tenant,
    enable_tenant_guard,
    make_engine,
    normalize_database_url,
    tenant_scope,
)
from app.migrations.postgres_rls import (
    POLICY_NAME,
    POLICY_PREDICATE,
    apply,
    apply_statements,
    ensure_rls,
    policy_allows,
    rollback,
    rollback_statements,
    verify,
)
from app.models import Agent, Tenant


def _register_all_models():
    from app import budgets, followup, leads, models, presales, properties, visits  # noqa: F401
    from app.brain import store as brain_store  # noqa: F401
    from app.decisions import store as decision_store  # noqa: F401
    from app.tool_safety import mcp_registry  # noqa: F401


def test_rls_covers_every_tenant_table_in_metadata():
    _register_all_models()
    tenant_tables = {name for name, table in Base.metadata.tables.items()
                     if "tenant_id" in table.c}
    # A new tenant table must join RLS_TENANT_TABLES or this fails loudly
    # instead of silently shipping without a policy.
    assert tenant_tables == set(RLS_TENANT_TABLES)
    assert TENANT_TABLES <= RLS_TENANT_TABLES
    assert "leads" in RLS_TENANT_TABLES
    assert "site_visits" in RLS_TENANT_TABLES


def test_policy_sql_for_every_tenant_table():
    for table in sorted(RLS_TENANT_TABLES):
        statements = apply_statements(table)
        joined = "\n".join(statements)
        assert 'ALTER TABLE "%s" ENABLE ROW LEVEL SECURITY' % table in joined
        assert 'ALTER TABLE "%s" FORCE ROW LEVEL SECURITY' % table in joined
        # Idempotent on an existing database: drop-if-exists, then create.
        assert "DROP POLICY IF EXISTS %s" % POLICY_NAME in joined
        assert "CREATE POLICY %s" % POLICY_NAME in joined
        assert joined.count(POLICY_PREDICATE) == 2  # USING + WITH CHECK
        assert "USING (" in joined and "WITH CHECK (" in joined
        # No NULL-tenant escape hatch.
        assert "tenant_id IS NULL" not in joined
    # Missing/garbage setting denies instead of erroring: missing_ok
    # current_setting plus a regex guard before the bigint cast.
    assert "current_setting('app.tenant_id', true)" in POLICY_PREDICATE
    assert "current_setting('app.system', true) = '1'" in POLICY_PREDICATE
    assert "~ '^[0-9]+$'" in POLICY_PREDICATE


def test_rollback_sql_is_idempotent():
    for table in sorted(RLS_TENANT_TABLES):
        joined = "\n".join(rollback_statements(table))
        assert "DROP POLICY IF EXISTS %s" % POLICY_NAME in joined
        assert "NO FORCE ROW LEVEL SECURITY" in joined
        assert "DISABLE ROW LEVEL SECURITY" in joined


def test_policy_predicate_cross_tenant_deny():
    # Bound to tenant 1: own rows only.
    assert policy_allows(1, "1", "0") is True
    assert policy_allows(2, "1", "0") is False
    # Missing / empty / garbage tenant setting: deny, never error, never all.
    for setting in (None, "", "abc", "1 OR 1=1", "-1", "1.0"):
        assert policy_allows(1, setting, "0") is False
        assert policy_allows(1, setting, None) is False
    # NULL tenant row: denied in tenant mode.
    assert policy_allows(None, "1", "0") is False
    # Trusted system session sees everything (worker/seed/registration),
    # including NULL-tenant rows so they can be repaired.
    assert policy_allows(2, "", "1") is True
    assert policy_allows(None, "", "1") is True


def test_sqlite_is_noop_and_default_unchanged():
    engine = make_engine("sqlite://")
    assert apply(engine) == []
    assert rollback(engine) == []
    assert verify(engine) == {}
    assert ensure_rls(engine) == []
    engine.dispose()
    # DATABASE_URL postgres path intact; SQLite default untouched.
    assert normalize_database_url(
        "postgres://u:p@host:5432/agentos"
    ) == "postgresql+psycopg://u:p@host:5432/agentos"
    assert normalize_database_url("sqlite:///./agentos.db") == "sqlite:///./agentos.db"


def test_session_context_state_machine(client):
    db = SessionLocal()
    try:
        # Fresh session: trusted system context.
        assert _desired_rls_context(db) == ("", "1")
        # Guard on, nobody bound: deny context.
        enable_tenant_guard(db)
        assert _desired_rls_context(db) == ("", "0")
        # Bound: tenant context, system off.
        tenant_id = db.scalar(select(Tenant.id).order_by(Tenant.id))
        bind_tenant(db, tenant_id)
        assert _desired_rls_context(db) == (str(tenant_id), "0")
        # tenant_scope restores the previous context on exit.
        other = tenant_id + 100000
        with tenant_scope(db, other):
            assert _desired_rls_context(db) == (str(other), "0")
        assert _desired_rls_context(db) == (str(tenant_id), "0")
        # SQLite: binding/querying still works exactly as before (the RLS
        # context push is a dialect-checked no-op, no set_config attempted).
        agents = db.scalars(select(Agent)).all()
        assert all(a.tenant_id == tenant_id for a in agents)
    finally:
        db.rollback()
        db.close()


@pytest.fixture()
def two_tenants(client):
    from app.brain.store import BrainDocument
    from app.leads import Lead

    db = SessionLocal()
    suffix = (db.scalar(select(Tenant.id).order_by(Tenant.id.desc())) or 0) + 1
    tenant_a = Tenant(slug="rls-a-%d" % suffix, name="RLS A")
    tenant_b = Tenant(slug="rls-b-%d" % suffix, name="RLS B")
    db.add_all([tenant_a, tenant_b])
    db.flush()
    lead_a = Lead(tenant_id=tenant_a.id, name="A Lead", phone="9000000001",
                  source="test")
    lead_b = Lead(tenant_id=tenant_b.id, name="B Lead", phone="9000000002",
                  source="test")
    doc_b = BrainDocument(tenant_id=tenant_b.id, kind="note", title="B doc",
                          body="secret")
    db.add_all([lead_a, lead_b, doc_b])
    db.commit()
    ids = {"a": tenant_a.id, "b": tenant_b.id, "lead_a": lead_a.id,
           "lead_b": lead_b.id, "doc_b": doc_b.id}
    db.close()
    return ids


def test_bound_session_cannot_read_other_tenant_lead(two_tenants):
    """Guard now covers leads/brain_documents too, not just core models."""
    from app.brain.store import BrainDocument
    from app.leads import Lead

    db = SessionLocal()
    try:
        bind_tenant(db, two_tenants["a"])
        # Predicate-free list is confined to tenant A.
        leads = db.scalars(select(Lead)).all()
        assert {lead.tenant_id for lead in leads} == {two_tenants["a"]}
        # Other tenant's row by id reads as missing, for both tables.
        assert db.get(Lead, two_tenants["lead_b"]) is None
        assert db.get(Lead, two_tenants["lead_a"]) is not None
        assert db.get(BrainDocument, two_tenants["doc_b"]) is None
        # Cross-tenant write while bound raises before flush.
        db.add(Lead(tenant_id=two_tenants["b"], name="X", phone="1",
                    source="test"))
        with pytest.raises(Exception) as excinfo:
            db.flush()
        assert "bound to tenant" in str(excinfo.value)
        db.rollback()
    finally:
        db.close()


@pytest.mark.skipif(
    not os.environ.get("TEST_POSTGRES_URL"),
    reason="live Postgres not available locally (no docker/psql); set "
           "TEST_POSTGRES_URL to a throwaway database to run")
def test_live_postgres_cross_tenant_deny():
    """Real RLS proof; only against a throwaway DB named by the operator."""
    from app.db import init_db
    from app.leads import Lead
    from app.models import WorkflowRun
    from sqlalchemy.orm import sessionmaker

    _register_all_models()
    engine = make_engine(os.environ["TEST_POSTGRES_URL"])
    assert engine.dialect.name == "postgresql"
    init_db(bind_engine=engine)  # create_all + RLS ensure
    status = verify(engine)
    assert status and all(all(flags.values()) for flags in status.values())

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    import time
    suffix = "%d-%d" % (os.getpid(), int(time.time()))
    db = factory()
    tenant_a = Tenant(slug="rls-live-a-%d" % suffix, name="Live A")
    tenant_b = Tenant(slug="rls-live-b-%d" % suffix, name="Live B")
    db.add_all([tenant_a, tenant_b])
    db.flush()
    # System session (unbound): lead intake + one run, like the smoke path.
    db.add_all([
        Lead(tenant_id=tenant_a.id, name="A", phone="9000000001", source="smoke"),
        Lead(tenant_id=tenant_b.id, name="B", phone="9000000002", source="smoke"),
        WorkflowRun(tenant_id=tenant_a.id, workflow_key="lead_response",
                    idempotency_key="rls-live-%d" % suffix, status="queued"),
    ])
    db.commit()
    a_id, b_id = tenant_a.id, tenant_b.id
    db.close()

    # Bound session: raw SQL is confined by the database itself.
    db = factory()
    bind_tenant(db, a_id)
    rows = db.execute(text(
        "SELECT tenant_id FROM leads WHERE phone IN ('9000000001', '9000000002') "
        "AND tenant_id IN (:a, :b)"), {"a": a_id, "b": b_id}).all()
    assert {row[0] for row in rows} == {a_id}
    # WITH CHECK: inserting another tenant's row is rejected by Postgres.
    with pytest.raises(Exception):
        db.execute(text(
            "INSERT INTO leads (tenant_id, name, phone, source, status, created_at) "
            "VALUES (:t, 'X', '1', 'smoke', 'new', now())"), {"t": b_id})
    db.rollback()
    db.close()

    # A bare connection that sets no context is denied, not errored.
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM leads")).scalar() == 0
    engine.dispose()
