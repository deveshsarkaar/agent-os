"""Live workforce: roster counts, scoping, status transitions, dispatch."""
import uuid
from datetime import timedelta

from sqlalchemy import select

from app import main as main_module
from app.company.workforce import build_workforce
from app.db import SessionLocal
from app.models import Agent, TaskRun, Tenant, WorkflowRun, utcnow
from app.orchestrator import enqueue

IT_EXPECTED = {"calling": 12, "outreach": 18, "sales": 15,
               "lead_research": 20, "content": 10}
DEMO_EXPECTED = {"leads": 5, "calling": 5, "followup": 5, "crm": 5,
                 "outreach": 5, "content": 5}


def test_workforce_30_employees_and_counts(client):
    body = client.get("/api/company/workforce?limit=200").json()
    assert body["company"]["brand_name"] == "Ghar Leads"
    assert body["summary"]["total"] == 30
    assert body["summary"]["working"] + body["summary"]["idle"] <= 30
    assert len(body["departments"]) == 6
    counts = {d["key"]: d["count"] for d in body["departments"]}
    assert counts == DEMO_EXPECTED
    assert len(body["employees"]) == 30
    for employee in body["employees"]:
        assert str(employee["id"]).startswith("ag_")
        for field in ("id", "name", "role", "department", "status",
                      "current_task", "last_active", "gender", "voice"):
            assert field in employee
    assert len(body["recent_activity"]) <= 30


def test_workforce_empty_tenant_zeros():
    with SessionLocal() as db:
        tenant = Tenant(slug="empty-" + uuid.uuid4().hex[:8],
                        name="Empty Co", pack_key="it_services")
        db.add(tenant)
        db.commit()
        body = build_workforce(db, tenant.id)
    assert body["summary"] == {"total": 0, "working": 0, "idle": 0,
                               "online": 0}
    assert len(body["departments"]) == 5
    assert all(d["count"] == 0 for d in body["departments"])
    assert body["employees"] == []
    assert body["recent_activity"] == []


def _tenant_with_agents(db):
    tenant = Tenant(slug="wf-" + uuid.uuid4().hex[:8], name="WF Co",
                    pack_key="it_services")
    db.add(tenant)
    db.flush()
    agents = {}
    for dept in IT_EXPECTED:
        agent = Agent(tenant_id=tenant.id, name=dept + " agent",
                      department=dept, role="Specialist")
        db.add(agent)
        agents[dept] = agent
    db.commit()
    return tenant, agents


def _queued_task(db, tenant_id, workflow_key, step):
    run = enqueue(db, tenant_id, workflow_key,
                  {"lead": {"name": "Acme"}, "instruction": "do it"})
    task = db.scalar(select(TaskRun).where(TaskRun.run_id == run.id,
                                           TaskRun.step == step))
    task.status = "running"  # keep the worker loop from claiming it
    task.lease_until = utcnow() + timedelta(minutes=5)
    db.commit()
    return run, task


def test_status_transition_working_to_idle_department_matched(monkeypatch):
    seen = {}

    class FakeProvider:
        def run(self, agent, step, payload):
            seen["department"] = agent.department
            seen["status"] = agent.status
            seen["current_task"] = agent.current_task
            return {"text": "ok", "provider": "fake", "tokens_in": 1,
                    "tokens_out": 2, "cost_micros": 0}

    monkeypatch.setattr(main_module, "get_provider", lambda: FakeProvider())
    with SessionLocal() as db:
        tenant, agents = _tenant_with_agents(db)
        _run, task = _queued_task(db, tenant.id, "it_calling", "call")
        main_module.execute_task(db, task)
        agent = db.get(Agent, agents["calling"].id)
        assert seen["department"] == "calling"
        assert seen["status"] == "working"
        assert "Acme" in seen["current_task"]
        assert agent.status == "idle"
        assert agent.current_task == "Waiting for work"
        # tenant scoping: this tenant sees only its own 5 agents
        body = build_workforce(db, tenant.id)
        assert body["summary"]["total"] == 5
        assert {e["department"] for e in body["employees"]} == set(IT_EXPECTED)


def test_status_reset_on_failure_and_approval(monkeypatch):
    class BoomProvider:
        def run(self, agent, step, payload):
            raise RuntimeError("provider down")

    monkeypatch.setattr(main_module, "get_provider", lambda: BoomProvider())
    with SessionLocal() as db:
        tenant, agents = _tenant_with_agents(db)
        _run, task = _queued_task(db, tenant.id, "it_content", "content")
        main_module.execute_task(db, task)
        agent = db.get(Agent, agents["content"].id)
        assert agent.status == "idle"
        assert agent.current_task == "Waiting for work"

        _run, task = _queued_task(db, tenant.id, "it_outreach", "send")
        main_module.execute_task(db, task)
        agent = db.get(Agent, agents["outreach"].id)
        assert agent.status == "idle"
        assert agent.current_task == "Waiting for work"
        assert db.get(TaskRun, task.id).status == "waiting_approval"


def test_dispatch_each_department(client):
    for department, workflow_key in (
            ("leads", "re_leads"), ("calling", "re_calling"),
            ("followup", "re_followup"), ("crm", "re_crm"),
            ("outreach", "re_outreach"), ("content", "re_content")):
        response = client.post("/api/company/workforce/dispatch", json={
            "department": department, "instruction": "test dispatch",
            "lead": {"name": "Acme", "company": "Acme Ltd"}})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["department"] == department
        assert body["workflow_key"] == workflow_key
        assert isinstance(body["run_id"], int)
        assert body["status"] in ("running", "completed")
        with SessionLocal() as db:
            run = db.get(WorkflowRun, body["run_id"])
            assert run is not None
            assert run.workflow_key == workflow_key


def test_dispatch_rejects_unknown_department(client):
    response = client.post("/api/company/workforce/dispatch",
                           json={"department": "unknown_department"})
    assert response.status_code == 400
