from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.followup import LeadTouch
from app.followup.service import due_followups, record_outbound, record_reply
from app.leads import Lead
from app.models import Tenant, WorkflowRun

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add_all([Tenant(id=1, slug="a", name="A"),
                     Tenant(id=2, slug="b", name="B")])
    session.commit()
    yield session
    session.close()


def make_lead(db, tenant_id, phone, outbound_days_ago=None, reply_days_ago=None):
    lead = Lead(tenant_id=tenant_id, name="Riya", phone=phone, source="portal")
    db.add(lead)
    db.commit()
    if outbound_days_ago is not None or reply_days_ago is not None:
        db.add(LeadTouch(
            tenant_id=tenant_id, lead_id=lead.id,
            last_outbound_at=(NOW - timedelta(days=outbound_days_ago)
                              if outbound_days_ago is not None else None),
            last_reply_at=(NOW - timedelta(days=reply_days_ago)
                           if reply_days_ago is not None else None)))
        db.commit()
    return lead


def test_two_plus_days_old_is_due(db):
    old = make_lead(db, 1, "9000000001", outbound_days_ago=3)
    exactly_two = make_lead(db, 1, "9000000002", outbound_days_ago=2)
    results = due_followups(db, 1, NOW)
    assert [r["lead_id"] for r in results] == [old.id, exactly_two.id]
    assert all(r["run_id"] and r["duplicate"] is False for r in results)
    runs = db.scalars(select(WorkflowRun).where(
        WorkflowRun.tenant_id == 1, WorkflowRun.workflow_key == "followup")).all()
    assert {r.id for r in runs} == {r["run_id"] for r in results}


def test_one_day_old_is_not_due(db):
    make_lead(db, 1, "9000000003", outbound_days_ago=1)
    make_lead(db, 1, "9000000004")  # never contacted: no state row
    assert due_followups(db, 1, NOW) == []
    assert db.scalars(select(WorkflowRun)).all() == []


def test_same_day_rerun_is_duplicate_not_new_run(db):
    lead = make_lead(db, 1, "9000000005", outbound_days_ago=4)
    first = due_followups(db, 1, NOW)
    second = due_followups(db, 1, NOW + timedelta(hours=3))
    assert first[0]["duplicate"] is False
    assert second == [{"lead_id": lead.id, "run_id": first[0]["run_id"],
                       "duplicate": True}]
    assert len(db.scalars(select(WorkflowRun)).all()) == 1


def test_next_day_enqueues_a_fresh_run(db):
    make_lead(db, 1, "9000000006", outbound_days_ago=4)
    first = due_followups(db, 1, NOW)
    tomorrow = due_followups(db, 1, NOW + timedelta(days=1))
    assert tomorrow[0]["duplicate"] is False
    assert tomorrow[0]["run_id"] != first[0]["run_id"]


def test_replied_lead_is_skipped(db):
    make_lead(db, 1, "9000000007", outbound_days_ago=5, reply_days_ago=4)
    assert due_followups(db, 1, NOW) == []


def test_reply_before_latest_outbound_still_due(db):
    # Reply was to an older message; we wrote again 3 days ago, no answer.
    lead = make_lead(db, 1, "9000000008", outbound_days_ago=3, reply_days_ago=6)
    assert [r["lead_id"] for r in due_followups(db, 1, NOW)] == [lead.id]


def test_cross_tenant_isolation(db):
    mine = make_lead(db, 1, "9000000009", outbound_days_ago=3)
    theirs = make_lead(db, 2, "9000000010", outbound_days_ago=3)
    assert [r["lead_id"] for r in due_followups(db, 1, NOW)] == [mine.id]
    other = due_followups(db, 2, NOW)
    assert [r["lead_id"] for r in other] == [theirs.id]
    assert other[0]["duplicate"] is False
    runs = db.scalars(select(WorkflowRun).order_by(WorkflowRun.id)).all()
    assert [(r.tenant_id, r.idempotency_key.split(":")[0]) for r in runs] == [
        (1, "1"), (2, "2")]


def test_record_helpers_upsert_and_gate_due(db):
    lead = make_lead(db, 1, "9000000011")
    record_outbound(db, 1, lead.id, at=NOW - timedelta(days=3))
    assert [r["lead_id"] for r in due_followups(db, 1, NOW)] == [lead.id]
    record_reply(db, 1, lead.id, at=NOW - timedelta(days=1))
    assert due_followups(db, 1, NOW + timedelta(days=1)) == []
    # One state row only, however many stamps land on it.
    assert len(db.scalars(select(LeadTouch)).all()) == 1
    with pytest.raises(ValueError):
        record_outbound(db, 2, lead.id, at=NOW)  # another tenant's lead
