import json
import uuid
from datetime import datetime, timedelta, timezone

from app.db import Base, SessionLocal, engine
from app.leads import Lead
from app.models import Approval, Meeting, UsageRecord, WorkflowRun
from app.properties import PropertyListing
from app.visits import SiteVisit


def auth(client, company):
    email = "reports-api-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": company,
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    return ({"Authorization": "Bearer " + resp.json()["token"]},
            resp.json()["tenant_id"])


def seed(tenant_id):
    Base.metadata.create_all(bind=engine, tables=[Lead.__table__])
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        lead = Lead(tenant_id=tenant_id, name="Riya", phone="9000000401",
                    source="portal", created_at=now)
        old_lead = Lead(tenant_id=tenant_id, name="Old", phone="9000000402",
                        source="portal", created_at=now - timedelta(days=10))
        db.add_all([lead, old_lead])
        db.flush()
        prop = PropertyListing(tenant_id=tenant_id, title="2BHK",
                               area="Indore", bhk=2, price=5000000)
        db.add(prop)
        db.flush()
        db.add(SiteVisit(tenant_id=tenant_id, lead_id=lead.id,
                         property_id=prop.id, slot_at=now, created_at=now))
        db.add(Meeting(tenant_id=tenant_id, topic="Review", started_at=now))
        run = WorkflowRun(
            tenant_id=tenant_id, workflow_key="lead_response",
            idempotency_key="rep-%s" % uuid.uuid4().hex, created_at=now,
            payload=json.dumps({"first_reply_seconds": 42}))
        db.add(run)
        db.flush()
        db.add(Approval(tenant_id=tenant_id, run_id=run.id,
                        status="pending", created_at=now))
        db.add(WorkflowRun(
            tenant_id=tenant_id, workflow_key="followup",
            idempotency_key="rep-%s" % uuid.uuid4().hex, created_at=now,
            payload="{}"))
        db.add(UsageRecord(tenant_id=tenant_id, cost_micros=2_000_000,
                           created_at=now))
        db.commit()


def test_summary_window_totals_previous_and_days(client):
    headers, tenant_id = auth(client, "Reports API")
    seed(tenant_id)
    resp = client.get("/api/reports/summary?days=7", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["window_days"] == 7
    assert len(body["days"]) == 7
    assert body["days"][-1]["leads"] == 1
    totals = body["totals"]
    assert totals["leads"] == 1
    assert totals["replies"] == 1
    assert totals["visits"] == 1
    assert totals["meetings"] == 1
    assert totals["approvals_pending"] == 1
    assert totals["cost_per_lead"] == 2.0
    # The 10-day-old lead sits in the previous 7-day window.
    assert body["previous"]["leads"] == 1
    assert body["previous"]["replies"] is None
    assert body["previous"]["cost_per_lead"] is None


def test_summary_30_days_and_bad_window(client):
    headers, tenant_id = auth(client, "Reports API 30")
    seed(tenant_id)
    resp = client.get("/api/reports/summary?days=30", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["window_days"] == 30
    assert len(resp.json()["days"]) == 30
    assert resp.json()["totals"]["leads"] == 2
    bad = client.get("/api/reports/summary?days=14", headers=headers)
    assert bad.status_code == 422


def test_summary_untracked_metrics_are_null_not_zero(client):
    headers, _ = auth(client, "Reports API Empty")
    resp = client.get("/api/reports/summary?days=7", headers=headers)
    assert resp.status_code == 200, resp.text
    totals = resp.json()["totals"]
    assert totals["leads"] == 0
    assert totals["replies"] is None
    assert totals["cost_per_lead"] is None


def test_summary_tenant_scoped(client):
    headers, tenant_id = auth(client, "Reports API Mine")
    _, other_id = auth(client, "Reports API Theirs")
    seed(other_id)
    resp = client.get("/api/reports/summary?days=7", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["totals"]["leads"] == 0


def test_top_services_real_counts(client):
    headers, tenant_id = auth(client, "Reports API Top")
    seed(tenant_id)
    resp = client.get("/api/reports/top-services?days=30", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["window_days"] == 30
    rows = {row["department_key"]: row for row in body["services"]}
    assert rows["leads"]["count"] == 2
    assert rows["leads"]["name"]
    assert rows["followup"]["count"] == 1
    assert rows["calling"]["count"] == 0
    counts = [row["count"] for row in body["services"]]
    assert counts == sorted(counts, reverse=True)
