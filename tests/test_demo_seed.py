import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.db import Base
from app.demo.seed import seed_demo, seed_demo_tenant
from app.leads import Lead
from app.main import create_app
from app.models import Agent, Approval, TaskRun, Tenant, WorkflowRun
from app.orchestrator import decide
from app.packs import load_pack


SEEDED = {"agents": 2, "leads": 3, "approvals": 1, "runs": 1}
EMPTY = {key: 0 for key in SEEDED}
MODELS = (Agent, Lead, Approval, WorkflowRun)
PACK_KEYS = sorted(path.stem for path in (Path(__file__).resolve().parents[1] / "app" / "packs").glob("*.json"))


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine, autoflush=False) as session:
        yield session
    engine.dispose()


def create_tenant(db, pack_key, slug=None):
    tenant = Tenant(name="Example", slug=slug or settings.demo_tenant_slug, pack_key=pack_key)
    db.add(tenant)
    db.flush()
    return tenant


def count(db, model, tenant_id):
    return db.scalar(select(func.count()).select_from(model).where(model.tenant_id == tenant_id))


def agents(db, tenant_id):
    rows = db.scalars(select(Agent).where(Agent.tenant_id == tenant_id).order_by(Agent.id))
    return [(row.department, row.name, row.role) for row in rows]


def expected_agents(pack_key):
    return [(department["key"], agent["name"], agent["role"])
            for department in load_pack(pack_key)["departments"] for agent in department["agents"]][:2]


@pytest.mark.parametrize("pack_key", PACK_KEYS)
def test_empty_demo_seeds_only_its_current_pack(db, pack_key):
    tenant = create_tenant(db, pack_key)
    assert seed_demo_tenant(db, tenant.id) == SEEDED
    db.commit()
    assert [count(db, model, tenant.id) for model in MODELS] == [2, 3, 1, 1]
    assert agents(db, tenant.id) == expected_agents(pack_key)
    lead_rows = db.scalars(select(Lead).where(Lead.tenant_id == tenant.id)).all()
    assert {lead.source for lead in lead_rows} == {f"demo-seed:{pack_key}"}
    messages = " ".join(lead.message for lead in lead_rows)
    assert all(locality in messages for locality in ("Andheri West", "Thane West", "Vashi"))
    assert {lead.name for lead in lead_rows} == {"Aarav Shah", "Ananya Rao", "Ishaan Mehta"}
    run = db.scalar(select(WorkflowRun).where(WorkflowRun.tenant_id == tenant.id))
    approval = db.scalar(select(Approval).where(Approval.tenant_id == tenant.id))
    assert json.loads(run.payload)["pack"] == pack_key
    assert approval.run_id == run.id and approval.status == "pending"
    assert count(db, TaskRun, tenant.id) == 0


def test_repeat_seed_returns_zeros_and_decision_does_not_queue_work(db):
    tenant = create_tenant(db, "clinic")
    assert seed_demo(db) == SEEDED
    run = db.scalar(select(WorkflowRun).where(WorkflowRun.tenant_id == tenant.id))
    assert decide(db, tenant.id, run.idempotency_key, True, "demo reviewer")
    assert seed_demo_tenant(db, tenant.id) == EMPTY
    assert seed_demo(db) == EMPTY
    assert [count(db, model, tenant.id) for model in MODELS] == [2, 3, 1, 1]
    assert count(db, TaskRun, tenant.id) == 0


def test_seed_isolated_from_other_tenant_and_uses_pack_names(db, monkeypatch):
    clinic = create_tenant(db, "clinic")
    estate = create_tenant(db, "real_estate", "second-test-demo")
    assert seed_demo_tenant(db, estate.id) == EMPTY
    assert seed_demo_tenant(db, clinic.id) == SEEDED
    assert [count(db, model, estate.id) for model in MODELS] == [0, 0, 0, 0]
    clinic_agents = agents(db, clinic.id)
    monkeypatch.setattr("app.demo.seed.settings", settings.__class__(demo_tenant_slug=estate.slug))
    assert seed_demo_tenant(db, estate.id) == SEEDED
    assert agents(db, estate.id) == expected_agents("real_estate")
    assert agents(db, clinic.id) == clinic_agents == expected_agents("clinic")
    assert {item[1] for item in clinic_agents} != {item[1] for item in agents(db, estate.id)}


def test_existing_demo_data_is_not_changed(db):
    tenant = create_tenant(db, "clinic")
    db.add(Agent(tenant_id=tenant.id, name="Existing", department="frontdesk", role="Staff"))
    assert seed_demo(db) == EMPTY
    assert agents(db, tenant.id) == [("frontdesk", "Existing", "Staff")]
    assert [count(db, model, tenant.id) for model in MODELS] == [1, 0, 0, 0]


def test_missing_tenant_or_demo_mode_off_is_noop(db, monkeypatch):
    assert seed_demo(db) == EMPTY
    assert seed_demo_tenant(db, 999) == EMPTY
    tenant = create_tenant(db, "clinic")
    monkeypatch.setattr("app.demo.seed.settings", settings.__class__(demo_mode=False))
    assert seed_demo(db) == EMPTY
    assert seed_demo_tenant(db, tenant.id) == EMPTY
    assert [count(db, model, tenant.id) for model in MODELS] == [0, 0, 0, 0]


def test_missing_current_pack_uses_configured_default_not_every_pack(db, monkeypatch):
    tenant = create_tenant(db, "")
    monkeypatch.setenv("DEFAULT_PACK", "clinic")
    assert seed_demo(db) == SEEDED
    assert agents(db, tenant.id) == expected_agents("clinic")
    assert [count(db, model, tenant.id) for model in MODELS] == [2, 3, 1, 1]


def test_rolling_back_seed_does_not_leave_marker_or_other_rows(db):
    tenant = create_tenant(db, "clinic")
    tenant_id = tenant.id
    db.commit()
    assert seed_demo_tenant(db, tenant_id) == SEEDED
    db.rollback()
    assert [count(db, model, tenant_id) for model in MODELS] == [0, 0, 0, 0]
    assert seed_demo_tenant(db, tenant_id) == SEEDED


def test_fresh_sqlite_boot_and_restart_seed_current_pack_once(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'demo.db'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False)
    monkeypatch.setattr("app.main.init_db", lambda: None)
    monkeypatch.setattr("app.main.SessionLocal", sessions)
    monkeypatch.setattr("app.main.worker_loop", lambda stop: None)
    monkeypatch.setenv("DEFAULT_PACK", "clinic")
    monkeypatch.setenv("ENABLED_PACKS", "clinic,real_estate")
    try:
        for _ in range(2):
            with TestClient(create_app()) as client, sessions() as db:
                assert client.get("/api/health").status_code == 200
                tenant_id = db.scalar(select(Tenant.id).where(Tenant.slug == settings.demo_tenant_slug))
                assert tenant_id is not None
                assert [count(db, model, tenant_id) for model in MODELS] == [2, 3, 1, 1]
                assert agents(db, tenant_id) == expected_agents("clinic")
                assert count(db, TaskRun, tenant_id) == 0
    finally:
        engine.dispose()
