"""T1 — tenant isolation proven by tests, not inspection."""
import pytest
from sqlalchemy import select, update

from app.db import SessionLocal, TenantIsolationError, bind_tenant, enable_tenant_guard
from app.decisions.store import DecisionPolicy
from app.models import Agent, Membership, Tenant, User, WorkflowRun, get_tenant_row
from app.security import resolve_tenant


@pytest.fixture()
def world(client):  # client fixture creates the schema
    """Two tenants, one run each; user_ab belongs to both, user_a only to A."""
    db = SessionLocal()
    suffix = db.scalar(select(Tenant).order_by(Tenant.id.desc()))
    n = (suffix.id if suffix else 0) + 1
    tenant_a = Tenant(slug="tenancy-a-%d" % n, name="Tenancy A")
    tenant_b = Tenant(slug="tenancy-b-%d" % n, name="Tenancy B")
    user_a = User(email="tenancy-a-%d@example.com" % n, password_hash="x")
    user_ab = User(email="tenancy-ab-%d@example.com" % n, password_hash="x")
    db.add_all([tenant_a, tenant_b, user_a, user_ab])
    db.flush()
    db.add_all([
        Membership(tenant_id=tenant_a.id, user_id=user_a.id),
        Membership(tenant_id=tenant_a.id, user_id=user_ab.id),
        Membership(tenant_id=tenant_b.id, user_id=user_ab.id),
    ])
    run_a = WorkflowRun(tenant_id=tenant_a.id, workflow_key="outreach",
                        idempotency_key="tenancy-a-%d" % n, status="queued")
    run_b = WorkflowRun(tenant_id=tenant_b.id, workflow_key="outreach",
                        idempotency_key="tenancy-b-%d" % n, status="queued")
    db.add_all([run_a, run_b,
                Agent(tenant_id=tenant_a.id, name="A Agent", department="leads"),
                Agent(tenant_id=tenant_b.id, name="B Agent", department="leads")])
    db.commit()
    ids = {"a": tenant_a.id, "b": tenant_b.id, "user_a": user_a.id,
           "user_ab": user_ab.id, "run_a": run_a.id, "run_b": run_b.id}
    db.close()
    return ids


def test_tenant_a_cannot_read_or_update_tenant_b_run(world):
    db = SessionLocal()
    try:
        user_a = db.get(User, world["user_a"])
        assert resolve_tenant(user_a, db) == world["a"]
        # Cross-tenant row looks exactly like a missing row.
        assert db.get(WorkflowRun, world["run_b"]) is None
        assert get_tenant_row(db, WorkflowRun, world["run_b"], world["a"]) is None
        assert get_tenant_row(db, WorkflowRun, world["run_a"], world["a"]) is not None
        # Even a predicate-free list query is confined to tenant A.
        runs = db.scalars(select(WorkflowRun)).all()
        assert {r.tenant_id for r in runs} == {world["a"]}
        # A bulk update aimed at B's run touches nothing.
        result = db.execute(update(WorkflowRun)
                            .where(WorkflowRun.id == world["run_b"])
                            .values(status="pwned"))
        assert result.rowcount == 0
        db.commit()
        # Writing a row stamped with B's tenant while bound to A raises.
        db.add(WorkflowRun(tenant_id=world["b"], workflow_key="outreach",
                           idempotency_key="cross-write", status="queued"))
        with pytest.raises(TenantIsolationError):
            db.flush()
        db.rollback()
    finally:
        db.close()
    check = SessionLocal()
    try:
        assert check.get(WorkflowRun, world["run_b"]).status == "queued"
    finally:
        check.close()


def test_member_of_both_tenants_sees_only_selected_tenant(world):
    db = SessionLocal()
    try:
        user_ab = db.get(User, world["user_ab"])
        assert resolve_tenant(user_ab, db, str(world["b"])) == world["b"]
        agents = db.scalars(select(Agent)).all()
        assert agents and {a.tenant_id for a in agents} == {world["b"]}
        assert db.get(WorkflowRun, world["run_a"]) is None
        assert db.get(WorkflowRun, world["run_b"]) is not None
        # Switching back rebinds and re-confines the same session.
        assert resolve_tenant(user_ab, db, str(world["a"])) == world["a"]
        agents = db.scalars(select(Agent)).all()
        assert agents and {a.tenant_id for a in agents} == {world["a"]}
    finally:
        db.close()


def test_missing_or_forged_header_falls_back_to_own_membership(world):
    db = SessionLocal()
    try:
        user_a = db.get(User, world["user_a"])
        assert resolve_tenant(user_a, db, "") == world["a"]
        assert resolve_tenant(user_a, db, str(world["b"])) == world["a"]  # forged
        assert resolve_tenant(user_a, db, "not-a-number") == world["a"]
        assert resolve_tenant(user_a, db, "999999999") == world["a"]
        assert db.get(WorkflowRun, world["run_b"]) is None
    finally:
        db.close()


def test_guard_raises_without_tenant_predicate(world):
    db = SessionLocal()
    try:
        bind_tenant(db, world["a"])
        # Decision-layer tables cannot be auto-filtered, so a predicate-free
        # query on them raises instead of leaking across tenants.
        with pytest.raises(TenantIsolationError):
            db.scalars(select(DecisionPolicy)).all()
        # With the predicate it runs and stays inside tenant A.
        rows = db.scalars(select(DecisionPolicy)
                          .where(DecisionPolicy.tenant_id == world["a"])).all()
        assert all(r.tenant_id == world["a"] for r in rows)
    finally:
        db.close()
    unbound = SessionLocal()
    try:
        enable_tenant_guard(unbound)
        with pytest.raises(TenantIsolationError):
            unbound.scalars(select(WorkflowRun)).all()
    finally:
        unbound.close()
