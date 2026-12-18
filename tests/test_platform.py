import uuid

from sqlalchemy import select

from app.db import SessionLocal
from app.models import TaskRun, Tenant
from app.orchestrator import claim, decide, enqueue, request_approval


def auth_headers(client, email=None, company="Acme"):
    email = email or ("owner-%s@example.com" % uuid.uuid4().hex[:8])
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": company, "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": "Bearer " + resp.json()["token"]}, resp.json()["tenant_id"]


def test_health_and_ready(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/ready").json()["status"] == "ready"


def test_register_login_and_me(client):
    headers, tenant_id = auth_headers(client, "login-check@example.com", "Login Check Pvt Ltd")
    me = client.get("/api/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["tenant_id"] == tenant_id


def test_taxonomy_preview_hides_irrelevant_departments(client):
    industries = client.get("/api/industries").json()
    assert len(industries) >= 27
    resp = client.post("/api/onboarding/preview", json={
        "industry": "manufacturing", "activities": ["production-plan", "quality-check"]})
    data = resp.json()
    slugs = {d["slug"] for d in data["departments"]}
    assert {"production", "quality"} <= slugs
    assert "ads" not in slugs and "leads" not in slugs
    assert any(c.startswith("erp.") for c in data["capabilities"])


def test_tenant_isolation_on_run_detail(client):
    headers_a, _ = auth_headers(client, "iso-a@example.com", "Iso A")
    headers_b, _ = auth_headers(client, "iso-b@example.com", "Iso B")
    with SessionLocal() as db:
        tenant_a = db.scalar(select(Tenant).where(Tenant.name == "Iso A"))
        run = enqueue(db, tenant_a.id, "outreach", {"lead": {"name": "A"}})
        run_id = run.id
    assert client.get("/api/runs/%d" % run_id, headers=headers_a).status_code == 200
    assert client.get("/api/runs/%d" % run_id, headers=headers_b).status_code == 404


def test_idempotent_enqueue(client):
    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).limit(1))
        key = "idem-" + uuid.uuid4().hex[:6]
        first = enqueue(db, tenant.id, "outreach", {"lead": {"name": "X"}}, key)
        second = enqueue(db, tenant.id, "outreach", {"lead": {"name": "X"}}, key)
        assert first.id == second.id
        tasks = db.scalars(select(TaskRun).where(TaskRun.run_id == first.id)).all()
        assert len(tasks) == 4


def test_approval_pauses_and_resumes(client):
    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).limit(1))
        key = "appr-" + uuid.uuid4().hex[:6]
        run = enqueue(db, tenant.id, "outreach", {"lead": {"name": "Y"}}, key)
        for _ in range(3):
            task = claim(db)
            task.status = "completed"
            nxt = db.scalar(select(TaskRun).where(TaskRun.run_id == run.id, TaskRun.status == "blocked"))
            if nxt:
                nxt.status = "queued"
            db.commit()
        send_task = db.scalar(select(TaskRun).where(TaskRun.run_id == run.id, TaskRun.step == "send"))
        assert send_task.status == "queued"
        request_approval(db, send_task, "Approval required before send")
        assert decide(db, tenant.id, key, True, "tester") is True


def test_agent_create_rejects_unknown_department(client):
    resp = client.post("/api/agents", json={"name": "Riya", "department": "not-a-department"})
    assert resp.status_code == 400
