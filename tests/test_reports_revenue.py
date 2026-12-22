"""Reports: real tenant metrics, null-vs-zero, window boundaries."""
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.followup import FollowUpTask, LeadTouch
from app.leads import Lead
from app.models import Approval, Tenant, WorkflowRun
from app.properties import PropertyListing
from app.reports.digest import build_digest
from app.reports.summary import build_summary
from app.visits import SiteVisit

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
# days=7 window: [2026-12-15 00:00 UTC, 2026-12-22 00:00 UTC)
START = datetime(2026, 12, 15, tzinfo=timezone.utc)
END = datetime(2026, 12, 22, tzinfo=timezone.utc)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([Tenant(id=1, slug="a", name="A"),
                         Tenant(id=2, slug="b", name="B"),
                         Tenant(id=3, slug="c", name="C")])
        session.commit()
        yield session


def lead(db, tenant_id, phone, created_at):
    row = Lead(tenant_id=tenant_id, name="Riya", phone=phone,
               source="portal", created_at=created_at)
    db.add(row)
    db.flush()
    return row


def seed_tenant_one(db):
    at_start = lead(db, 1, "9000000001", START)                 # in window
    lead(db, 1, "9000000002", datetime(2026, 12, 14, 23, 59,
                                       tzinfo=timezone.utc))    # before
    lead(db, 1, "9000000003", END)                              # at end: out
    today = lead(db, 1, "9000000004", NOW)                      # in window
    prop = PropertyListing(tenant_id=1, title="Flat", area="Palasia",
                           price=5_000_000, bhk=2, status="active")
    sold = PropertyListing(tenant_id=1, title="Sold flat", area="Palasia",
                           price=6_000_000, bhk=3, status="sold")
    db.add_all([prop, sold])
    db.flush()
    visits = [
        # booked in window, completed slot in window
        SiteVisit(tenant_id=1, lead_id=at_start.id, property_id=prop.id,
                  slot_at=datetime(2026, 12, 20, 11), status="completed",
                  created_at=datetime(2026, 12, 19, tzinfo=timezone.utc)),
        SiteVisit(tenant_id=1, lead_id=today.id, property_id=prop.id,
                  slot_at=datetime(2026, 12, 21, 11), status="no_show",
                  created_at=NOW),
        # booked before window, cancelled slot in window
        SiteVisit(tenant_id=1, lead_id=at_start.id, property_id=sold.id,
                  slot_at=datetime(2026, 12, 18, 11), status="cancelled",
                  created_at=datetime(2026, 12, 1, tzinfo=timezone.utc)),
    ]
    db.add_all(visits)
    db.add_all([
        FollowUpTask(tenant_id=1, lead_id=today.id, status="completed",
                     due_at=datetime(2026, 12, 20, 10),
                     completed_at=datetime(2026, 12, 20, 12),
                     idempotency_key="done-1"),
        FollowUpTask(tenant_id=1, lead_id=today.id, status="pending",
                     due_at=datetime(2020, 1, 1),  # long overdue: due now
                     idempotency_key="due-1"),
        FollowUpTask(tenant_id=1, lead_id=today.id, status="pending",
                     due_at=datetime(2999, 1, 1),  # upcoming, not due
                     idempotency_key="up-1"),
    ])
    run = WorkflowRun(tenant_id=1, workflow_key="lead_response",
                      status="running", idempotency_key="r-1", created_at=NOW)
    db.add(run)
    db.flush()
    db.add(Approval(tenant_id=1, run_id=run.id, status="pending",
                    created_at=NOW))
    db.commit()


def test_summary_totals_and_window_boundaries(db):
    seed_tenant_one(db)
    body = build_summary(db, 1, days=7, now=NOW)
    assert body["window_days"] == 7 and len(body["days"]) == 7
    assert len(body["series"]) == 7
    assert body["series"][0]["date"] == "2026-12-15"
    assert body["series"][0]["leads"] == 1      # exactly at start: in
    assert sum(row["leads"] for row in body["series"]) == 2  # end excluded
    totals = body["totals"]
    assert totals["leads"] == 2
    assert totals["visits_booked"] == 2
    assert totals["visits_completed"] == 1
    assert totals["visits_no_show"] == 1
    assert totals["visits_cancelled"] == 1
    assert totals["followups_completed"] == 1
    assert totals["followups_due"] == 1
    assert totals["approvals_pending"] == 1
    assert totals["inventory"] == {"active": 1, "archived": 0, "sold": 1}
    assert totals["visit_completion_rate"] == 0.5
    assert totals["lead_to_visit_rate"] == 1.0
    # No reply tracking rows for tenant 1: unknown, not zero.
    assert totals["replies"] is None


def test_replies_null_vs_zero_vs_counted(db):
    tracked = lead(db, 2, "9000000010", NOW)
    quiet = lead(db, 3, "9000000011", NOW)
    db.add_all([
        LeadTouch(tenant_id=2, lead_id=tracked.id,
                  last_outbound_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
                  last_reply_at=datetime(2026, 12, 20, tzinfo=timezone.utc)),
        LeadTouch(tenant_id=3, lead_id=quiet.id,
                  last_outbound_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
                  last_reply_at=None),
    ])
    db.commit()
    assert build_summary(db, 2, days=7, now=NOW)["totals"]["replies"] == 1
    # Tracking exists but nobody replied: a real zero.
    assert build_summary(db, 3, days=7, now=NOW)["totals"]["replies"] == 0
    # Reply outside the 7-day window is not counted in it.
    assert build_summary(db, 2, days=30, now=NOW)["totals"]["replies"] == 1


def test_empty_tenant_zeros_and_null_rates(db):
    body = build_summary(db, 1, days=30, now=NOW)
    totals = body["totals"]
    assert totals["leads"] == 0 and totals["visits_booked"] == 0
    assert totals["followups_due"] == 0 and totals["approvals_pending"] == 0
    assert totals["replies"] is None
    assert totals["visit_completion_rate"] is None  # no division by zero
    assert totals["lead_to_visit_rate"] is None
    assert all(row["leads"] == 0 for row in body["series"])


def test_digest_additive_keys_and_isolation(db):
    seed_tenant_one(db)
    body = build_digest(db, 1, now=NOW)
    assert body["leads_today"] == 1
    assert body["visits_booked_today"] == 1
    assert body["visits_no_show_today"] == 1
    assert body["visits_completed_today"] == 0
    assert body["followups_due"] == 1
    assert body["replies_today"] is None
    assert body["inventory"]["active"] == 1
    assert "site visits" in body["text"]
    other = build_digest(db, 2, now=NOW)
    assert other["leads_today"] == 0
    assert other["visits_booked_today"] == 0
    assert other["followups_due"] == 0
    assert other["approvals_pending"] == 0


def test_summary_and_digest_via_api_empty_tenant(client):
    email = "rep-%s@example.com" % uuid.uuid4().hex[:10]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": "Rep Realty", "industry": "real-estate"})
    headers = {"Authorization": "Bearer " + resp.json()["token"]}
    for days in (7, 30):
        body = client.get("/api/reports/summary?days=%d" % days,
                          headers=headers).json()
        assert body["window_days"] == days
        assert body["totals"]["leads"] == 0
        assert body["totals"]["replies"] is None
        assert body["totals"]["lead_to_visit_rate"] is None
    digest = client.get("/api/reports/digest", headers=headers).json()
    assert digest["visits_booked_today"] == 0
    assert digest["followups_due"] == 0
    assert digest["replies_today"] is None
