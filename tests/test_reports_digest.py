import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.db import Base, SessionLocal, engine
from app.leads import Lead
from app.models import Approval, WorkflowRun


@contextmanager
def demo_mode(value):
    old = settings.demo_mode
    object.__setattr__(settings, "demo_mode", value)
    try:
        yield
    finally:
        object.__setattr__(settings, "demo_mode", old)


def auth(client, company):
    email = "digest-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": company,
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    return ({"Authorization": "Bearer " + resp.json()["token"]},
            resp.json()["tenant_id"])


def _run(db, tenant_id, when):
    run = WorkflowRun(tenant_id=tenant_id, workflow_key="lead_response",
                      status="running",
                      idempotency_key="digest-%s" % uuid.uuid4().hex,
                      created_at=when)
    db.add(run)
    db.flush()
    return run


def test_digest_empty_zeros_and_hinglish_text(client):
    headers, tenant_id = auth(client, "Digest Empty")
    resp = client.get("/api/reports/digest", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["tenant_id"] == tenant_id
    assert body["leads_today"] == 0
    assert body["runs_today"] == 0
    assert body["approvals_created_today"] == 0
    assert body["approvals_pending"] == 0
    assert body["conversions_today"] == 0
    assert "converted/won" in body["conversions_note"]
    assert "Aaj" in body["text"]
    assert "naye leads" in body["text"]
    assert "pending" in body["text"]


def test_digest_counts_today_and_pending_separately(client):
    headers, tenant_id = auth(client, "Digest Counts")
    Base.metadata.create_all(bind=engine, tables=[Lead.__table__])
    now = datetime.now(timezone.utc)
    yesterday = now - timedelta(days=1)
    with SessionLocal() as db:
        db.add_all([
            Lead(tenant_id=tenant_id, name="Riya", phone="9000000401",
                 source="portal", created_at=now),
            Lead(tenant_id=tenant_id, name="Aman", phone="9000000402",
                 source="portal", created_at=now),
            Lead(tenant_id=tenant_id, name="Purana", phone="9000000403",
                 source="portal", created_at=yesterday),
        ])
        run_today = _run(db, tenant_id, now)
        run_old = _run(db, tenant_id, yesterday)
        db.add_all([
            Approval(tenant_id=tenant_id, run_id=run_today.id,
                     status="pending", created_at=now),
            Approval(tenant_id=tenant_id, run_id=run_today.id,
                     status="approved", created_at=now),
            Approval(tenant_id=tenant_id, run_id=run_old.id,
                     status="pending", created_at=yesterday),
        ])
        db.commit()
    resp = client.get("/api/reports/digest", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["leads_today"] == 2
    assert body["runs_today"] == 1
    # Aaj bane = 2 (pending + approved); pending kul = 2
    # (aaj wala pending + kal wala pending) — dono alag numbers hain.
    assert body["approvals_created_today"] == 2
    assert body["approvals_pending"] == 2
    assert body["conversions_today"] == 0
    assert "2 naye leads" in body["text"]


def test_digest_cross_tenant_isolation(client):
    headers_a, tenant_a = auth(client, "Digest Tenant A")
    headers_b, _ = auth(client, "Digest Tenant B")
    Base.metadata.create_all(bind=engine, tables=[Lead.__table__])
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        db.add(Lead(tenant_id=tenant_a, name="Sirf A", phone="9000000404",
                    source="portal", created_at=now))
        run = _run(db, tenant_a, now)
        db.add(Approval(tenant_id=tenant_a, run_id=run.id,
                        status="pending", created_at=now))
        db.commit()
    body_a = client.get("/api/reports/digest", headers=headers_a).json()
    assert body_a["leads_today"] == 1
    assert body_a["approvals_pending"] == 1
    body_b = client.get("/api/reports/digest", headers=headers_b).json()
    assert body_b["leads_today"] == 0
    assert body_b["runs_today"] == 0
    assert body_b["approvals_created_today"] == 0
    assert body_b["approvals_pending"] == 0


def test_digest_demo_on_without_token_and_off_401(client):
    with demo_mode(True):
        resp = client.get("/api/reports/digest")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert "leads_today" in body
        assert "Aaj" in body["text"]
    with demo_mode(False):
        assert client.get("/api/reports/digest").status_code == 401
