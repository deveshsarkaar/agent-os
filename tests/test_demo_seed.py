import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db import Base
from app.demo.seed import seed_demo, seed_demo_pack
from app.leads import Lead
from app.models import Agent, Approval, TaskRun, Tenant, WorkflowRun
from app.packs import list_packs, load_pack


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine)() as session:
        yield session


def count(db, model, *where):
    return db.scalar(select(func.count()).select_from(model).where(*where))


def demo_tenant(db):
    return db.scalar(select(Tenant).where(Tenant.slug == settings.demo_tenant_slug))


def test_every_pack_gets_2_agents_3_leads_1_approval_1_run(db):
    summary = seed_demo(db)
    tenant = demo_tenant(db)
    assert tenant is not None
    assert sorted(summary) == sorted(list_packs())
    for key in list_packs():
        pack = load_pack(key)
        first_two = [(dept["key"], spec["name"], spec["role"])
                       for dept in pack["departments"]
                       for spec in dept["agents"]][:2]
        present = {(a.department, a.name, a.role) for a in db.scalars(
            select(Agent).where(Agent.tenant_id == tenant.id))}
        assert all(triple in present for triple in first_two), key
        assert count(db, Lead, Lead.tenant_id == tenant.id,
                     Lead.source == "demo-seed:%s" % key) == 3, key
        run = db.scalar(select(WorkflowRun).where(
            WorkflowRun.tenant_id == tenant.id,
            WorkflowRun.idempotency_key == "demo-seed:%s:approval" % key))
        assert run is not None, key
        assert count(db, Approval, Approval.run_id == run.id,
                     Approval.status == "pending") == 1, key
    assert count(db, Lead, Lead.tenant_id == tenant.id) == 3 * len(list_packs())
    assert count(db, Approval, Approval.tenant_id == tenant.id) == len(list_packs())
    assert count(db, WorkflowRun, WorkflowRun.tenant_id == tenant.id) == len(list_packs())


def test_seed_is_idempotent(db):
    seed_demo(db)
    tenant = demo_tenant(db)
    before = {model: count(db, model, model.tenant_id == tenant.id)
              for model in (Agent, Lead, Approval, WorkflowRun, TaskRun)}
    again = seed_demo(db)
    assert all(added == {"agents": 0, "leads": 0, "approvals": 0, "runs": 0}
               for added in again.values())
    after = {model: count(db, model, model.tenant_id == tenant.id)
             for model in (Agent, Lead, Approval, WorkflowRun, TaskRun)}
    assert after == before


def test_single_pack_seed_adds_exactly_2_3_1_1(db):
    tenant = Tenant(slug=settings.demo_tenant_slug, name="Demo Company",
                    pack_key="clinic")
    db.add(tenant)
    db.flush()
    added = seed_demo_pack(db, tenant, "clinic")
    db.commit()
    assert added == {"agents": 2, "leads": 3, "approvals": 1, "runs": 1}
    assert tenant.pack_key == "clinic"  # existing demo tenant is reused, not reset


def test_approval_is_parked_and_decidable(db):
    seed_demo(db, ["real_estate"])
    tenant = demo_tenant(db)
    task = db.scalar(select(TaskRun).where(TaskRun.tenant_id == tenant.id))
    assert task.step == "send"
    assert task.status == "waiting_approval"  # worker must never claim demo work
    from app.orchestrator import decide
    assert decide(db, tenant.id, "demo-seed:real_estate:approval", True, "test")
    approval = db.scalar(select(Approval).where(Approval.tenant_id == tenant.id))
    assert approval.status == "approved"
    # a decided demo approval is not resurrected by reseeding
    assert seed_demo(db, ["real_estate"])["real_estate"]["approvals"] == 0
    assert count(db, Approval, Approval.tenant_id == tenant.id) == 1


def test_no_seed_outside_demo_mode(db):
    object.__setattr__(settings, "demo_mode", False)
    try:
        assert seed_demo(db) == {}
    finally:
        object.__setattr__(settings, "demo_mode", True)
    assert demo_tenant(db) is None
