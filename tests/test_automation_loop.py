"""M-PROD-09 automation loop: fake clock, DB rows asserted, no network."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.followup import FollowUpTask, LeadTouch
from app.leads import Lead
from app.models import EventOutbox, Tenant
from app.properties import PropertyListing
from app.scheduler import (
    CADENCE_DAYS,
    crm_sync,
    daily_owner_report,
    missed_call_rescue,
    no_show_stopper,
    process_cadence,
    record_opt_out,
    schedule_cadence,
    tick,
    verify_reschedule_token,
)
from app.visits import SiteVisit

ANCHOR = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


class FakeRouter:
    def __init__(self, status="sent"):
        self.status = status
        self.calls = []
        self._seen = {}

    def send(self, db, tenant_id, **kwargs):
        key = kwargs.get("idempotency_key", "")
        if key in self._seen:
            return {**self._seen[key], "duplicate": True}
        self.calls.append({"tenant_id": tenant_id, **kwargs})
        result = {"status": self.status, "error_code": None,
                  "duplicate": False, "record_id": len(self.calls)}
        self._seen[key] = result
        return result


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


def make_lead(db, tenant_id=1, phone="9876543210", status="new",
              message="", created_at=None):
    lead = Lead(tenant_id=tenant_id, name="Riya", phone=phone,
                source="portal", status=status, message=message)
    if created_at is not None:
        lead.created_at = created_at
    db.add(lead)
    db.commit()
    return lead


def records(db, tenant_id=1):
    rows = db.scalars(select(EventOutbox).where(
        EventOutbox.tenant_id == tenant_id,
        EventOutbox.kind == "automation_record")).all()
    return [json.loads(r.payload) for r in rows]


# ------------------------------------------------------------------ cadence
def test_cadence_schedules_day_1_3_7_14_idempotently(db):
    lead = make_lead(db)
    first = schedule_cadence(db, 1, lead.id, ANCHOR, opt_in=True)
    assert [t["day"] for t in first["tasks"]] == list(CADENCE_DAYS)
    dues = [datetime.fromisoformat(t["due_at"]) for t in first["tasks"]]
    assert dues == [ANCHOR + timedelta(days=d) for d in (1, 3, 7, 14)]
    again = schedule_cadence(db, 1, lead.id, ANCHOR, opt_in=True)
    assert again["duplicate"] is True
    assert len(db.scalars(select(FollowUpTask)).all()) == 4


def test_cadence_process_sends_due_once(db):
    lead = make_lead(db)
    schedule_cadence(db, 1, lead.id, ANCHOR, opt_in=True)
    router = FakeRouter()
    early = process_cadence(db, 1, ANCHOR + timedelta(hours=12), router)
    assert early == [] and router.calls == []
    due = process_cadence(db, 1, ANCHOR + timedelta(days=1), router)
    assert [(r["day"], r["status"]) for r in due] == [(1, "sent")]
    rerun = process_cadence(db, 1, ANCHOR + timedelta(days=1), router)
    assert rerun == [] and len(router.calls) == 1
    task = db.scalars(select(FollowUpTask).order_by(FollowUpTask.id)).first()
    assert task.status == "completed"


def test_cadence_stops_on_reply_won_and_opt_out(db):
    replied = make_lead(db, phone="9000000001")
    schedule_cadence(db, 1, replied.id, ANCHOR, opt_in=True)
    db.add(LeadTouch(tenant_id=1, lead_id=replied.id,
                     last_reply_at=ANCHOR + timedelta(hours=2)))
    db.commit()
    router = FakeRouter()
    out = process_cadence(db, 1, ANCHOR + timedelta(days=3), router)
    assert out and all(r["status"] == "stopped" and r["reason"] == "replied"
                       for r in out)
    assert router.calls == []

    won = make_lead(db, phone="9000000002", status="won")
    assert schedule_cadence(db, 1, won.id, ANCHOR)["status"] == "stopped"

    opted = make_lead(db, phone="9000000003")
    record_opt_out(db, 1, opted.id, ANCHOR)
    result = schedule_cadence(db, 1, opted.id, ANCHOR, opt_in=True)
    assert result["status"] == "stopped" and result["reason"] == "opted_out"


def test_cadence_without_opt_in_never_sends(db):
    lead = make_lead(db)
    schedule_cadence(db, 1, lead.id, ANCHOR, opt_in=False)
    router = FakeRouter()
    out = process_cadence(db, 1, ANCHOR + timedelta(days=1), router)
    assert out[0]["status"] == "needs_opt_in" and router.calls == []
    again = process_cadence(db, 1, ANCHOR + timedelta(days=1), router)
    assert again[0]["duplicate"] is True


# ------------------------------------------------------------- missed call
def test_missed_call_rescue_once_per_call(db):
    router = FakeRouter()
    first = missed_call_rescue(db, 1, call_id="c1", phone="9876543210",
                               name="Riya", opt_in=True, now=ANCHOR,
                               router=router)
    assert first["status"] == "sent" and len(router.calls) == 1
    assert router.calls[0]["channel"] == "whatsapp"
    again = missed_call_rescue(db, 1, call_id="c1", phone="9876543210",
                               opt_in=True, now=ANCHOR, router=router)
    assert again["duplicate"] is True and len(router.calls) == 1


def test_missed_call_no_opt_in_and_sensitive(db):
    router = FakeRouter()
    out = missed_call_rescue(db, 1, call_id="c2", phone="9876543210",
                             opt_in=False, router=router)
    assert out["status"] == "needs_opt_in" and router.calls == []
    human = missed_call_rescue(db, 1, call_id="c3", phone="9876543210",
                               interest="refund legal", opt_in=True,
                               router=router)
    assert human["status"] == "needs_human" and router.calls == []
    assert {r["status"] for r in records(db)} == {"needs_opt_in",
                                                  "needs_human"}


# ----------------------------------------------------------------- no-show
def make_visit(db, slot, status="scheduled", tenant_id=1):
    lead = make_lead(db, tenant_id=tenant_id)
    prop = PropertyListing(tenant_id=tenant_id, title="Flat", area="Andheri", price=10000000, bhk=2)
    db.add(prop)
    db.commit()
    visit = SiteVisit(tenant_id=tenant_id, lead_id=lead.id,
                      property_id=prop.id,
                      slot_at=slot.replace(tzinfo=None), status=status)
    db.add(visit)
    db.commit()
    return visit


def test_no_show_reminder_and_reschedule_link(db):
    slot = ANCHOR + timedelta(days=2)
    visit = make_visit(db, slot)
    router = FakeRouter()
    early = no_show_stopper(db, 1, visit.id, ANCHOR, opt_in=True,
                            base_url="https://example.test", router=router)
    assert early["status"] == "not_due"
    reminder = no_show_stopper(db, 1, visit.id, slot - timedelta(hours=2),
                               opt_in=True,
                               base_url="https://example.test", router=router)
    assert reminder["status"] == "sent" and reminder["phase"] == "reminder"
    link = reminder["reschedule_link"]
    assert link.startswith("https://example.test/reschedule?visit=")
    assert link in router.calls[0]["text"]
    token = link.rsplit("token=", 1)[1]
    exp = int(link.split("exp=")[1].split("&")[0])
    assert verify_reschedule_token(1, visit.id, exp, token,
                                   slot - timedelta(hours=2))
    assert not verify_reschedule_token(1, visit.id, exp, "bad",
                                       slot - timedelta(hours=2))
    after = no_show_stopper(db, 1, visit.id, slot + timedelta(hours=1),
                            opt_in=True, base_url="https://example.test",
                            router=router)
    assert after["phase"] == "no_show" and after["status"] == "sent"
    again = no_show_stopper(db, 1, visit.id, slot + timedelta(hours=2),
                            opt_in=True, base_url="https://example.test",
                            router=router)
    assert again["duplicate"] is True and len(router.calls) == 2


def test_no_show_without_base_url_is_needs_config(db, monkeypatch):
    monkeypatch.delenv("RESCHEDULE_BASE_URL", raising=False)
    monkeypatch.delenv("RESCHEDULE_BASE_URL_TENANT_1", raising=False)
    slot = ANCHOR + timedelta(days=1)
    visit = make_visit(db, slot)
    router = FakeRouter()
    out = no_show_stopper(db, 1, visit.id, slot - timedelta(hours=1),
                          opt_in=True, router=router)
    assert out["status"] == "needs_config" and router.calls == []
    assert "reschedule_link" not in out


# ------------------------------------------------------------ daily report
def test_daily_report_8pm_ist_once_with_real_counts(db):
    # 2026-12-01 15:00 UTC = 20:30 IST.
    evening = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
    make_lead(db, created_at=datetime(2026, 12, 1, 5, 0,
                                      tzinfo=timezone.utc))
    make_lead(db, phone="9000000009",
              created_at=datetime(2026, 11, 30, 5, 0, tzinfo=timezone.utc))
    before = daily_owner_report(db, 1, evening - timedelta(hours=2))
    assert before["status"] == "not_due"
    router = FakeRouter()
    out = daily_owner_report(db, 1, evening, recipient="9876543210",
                             router=router)
    assert out["status"] == "sent"
    assert out["report"]["day"] == "2026-12-01"
    assert out["report"]["timezone"] == "Asia/Kolkata"
    assert out["report"]["leads_today"] == 1
    assert out["report"]["median_first_reply_seconds"] is None
    again = daily_owner_report(db, 1, evening + timedelta(hours=1),
                               recipient="9876543210", router=router)
    assert again["duplicate"] is True and len(router.calls) == 1


def test_daily_report_no_recipient_dry_run(db, monkeypatch):
    monkeypatch.delenv("OWNER_REPORT_RECIPIENT", raising=False)
    monkeypatch.delenv("OWNER_REPORT_RECIPIENT_TENANT_1", raising=False)
    evening = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
    out = daily_owner_report(db, 1, evening)
    assert out["status"] == "dry_run" and out["report"]["leads_today"] == 0


# ---------------------------------------------------------------- CRM sync
def test_crm_sync_flags_duplicate_phone_formats(db):
    first = make_lead(db, phone="+91 98765 43210")
    dupe = make_lead(db, phone="09876543210")
    other = make_lead(db, phone="9000000001", message="mail a@b.example")
    dupe_email = make_lead(db, phone="9000000002",
                           message="contact A@b.example please")
    out = crm_sync(db, 1, ANCHOR)
    assert out == {"automation": "crm_sync", "tenant_id": 1, "leads": 4,
                   "synced": 2, "duplicates_flagged": 2}
    flagged = {r["lead_id"]: r["duplicate_of"] for r in records(db)
               if r["status"] == "duplicate_flagged"}
    assert flagged == {dupe.id: first.id, dupe_email.id: other.id}
    # Non-destructive + idempotent re-sync.
    assert len(db.scalars(select(Lead)).all()) == 4
    again = crm_sync(db, 1, ANCHOR)
    assert again["synced"] == 0 and again["duplicates_flagged"] == 0


def test_crm_sync_cross_tenant_same_phone_not_merged(db):
    make_lead(db, tenant_id=1, phone="9876543210")
    make_lead(db, tenant_id=2, phone="+91 9876543210")
    assert crm_sync(db, 1, ANCHOR)["duplicates_flagged"] == 0
    assert crm_sync(db, 2, ANCHOR)["duplicates_flagged"] == 0
    with pytest.raises(ValueError):
        schedule_cadence(db, 2, 1, ANCHOR)


def test_tick_is_idempotent(db):
    lead = make_lead(db)
    schedule_cadence(db, 1, lead.id, ANCHOR, opt_in=True)
    router = FakeRouter()
    evening = datetime(2026, 12, 2, 15, 0, tzinfo=timezone.utc)
    first = tick(db, evening, tenant_id=1, router=router)
    calls = len(router.calls)
    second = tick(db, evening, tenant_id=1, router=router)
    assert len(router.calls) == calls
    assert first["tenants"]["1"]["daily_report"]["status"] in (
        "dry_run", "sent")
    assert second["tenants"]["1"]["daily_report"]["duplicate"] is True
