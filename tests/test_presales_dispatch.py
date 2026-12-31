"""Dispatch-plan re-checks + 24x7 scheduler (builds on #182 queues).

Pins: stop conditions incl. max attempts re-checked at dispatch-plan
time, calls only in the region daytime window, message quiet hours,
lead-reply queue + visit reminders queued approval-gated, owner digest
generated + queued (never sent, honest when empty), idempotent
tenant-scoped tick with a run log. Nothing here sends or calls.
"""
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.followup import FollowUpTask, LeadTouch
from app.leads import Lead
from app.models import AuditEvent, EventOutbox, Tenant, User
from app.presales_dispatch import service
from app.presales_dispatch.dispatch import build_dispatch_plan
from app.presales_dispatch.routes import router
from app.presales_dispatch.windows import (
    WindowConfig, is_allowed, next_allowed_at)
from app.presales_nurturing import planner
from app.presales_nurturing.service import enqueue_nurturing
from app.properties import PropertyListing
from app.security import current_user
from app.visits import SiteVisit

# 2027-01-01 10:00 IST (inside window) and 23:30 IST (quiet hours).
DAY = datetime(2027, 1, 1, 4, 30, tzinfo=timezone.utc)
NIGHT = datetime(2027, 1, 1, 18, 0, tzinfo=timezone.utc)
EVENING = datetime(2027, 1, 1, 15, 0, tzinfo=timezone.utc)  # 20:30 IST


def item(**kw):
    base = {"id": 1, "lead_id": 1, "kind": "nurture", "channel": "call",
            "template_key": "nurture_intro_call",
            "approval_status": "approved", "due_at": DAY}
    base.update(kw)
    return base


# ---------------------------------------------------------------- windows
def test_call_window_default_ist_9_to_21():
    cfg = WindowConfig()
    assert cfg.describe()["timezone"] == "Asia/Kolkata"
    assert is_allowed("call", DAY, cfg)
    assert not is_allowed("call", NIGHT, cfg)
    # Deferred to next 09:00 IST = 03:30 UTC next day.
    assert next_allowed_at("call", NIGHT, cfg) == datetime(
        2027, 1, 2, 3, 30, tzinfo=timezone.utc)
    # 07:00 IST defers to 09:00 IST the same day.
    early = datetime(2027, 1, 1, 1, 30, tzinfo=timezone.utc)
    assert next_allowed_at("whatsapp", early, cfg) == datetime(
        2027, 1, 1, 3, 30, tzinfo=timezone.utc)


def test_windows_configurable_and_bad_tz_falls_back():
    dubai = WindowConfig(tz_name="Asia/Dubai", call_start_hour=10,
                         call_end_hour=20)
    # 04:30 UTC = 08:30 Dubai: outside a 10-20 call window.
    assert not is_allowed("call", DAY, dubai)
    assert next_allowed_at("call", DAY, dubai) == datetime(
        2027, 1, 1, 6, 0, tzinfo=timezone.utc)
    assert WindowConfig(tz_name="No/Such_Zone").effective_tz_name == \
        "Asia/Kolkata"
    with pytest.raises(ValueError):
        WindowConfig(call_start_hour=21, call_end_hour=9)


# ------------------------------------------------------------- dispatch plan
@pytest.mark.parametrize("lead,reason", [
    ({"status": "visit_booked"}, "visit_booked"),
    ({"opted_out": True, "status": "qualified"}, "opted_out"),
    ({"status": "won"}, "won"),
    ({"status": "lost"}, "lost"),
])
def test_dispatch_rechecks_stop_conditions(lead, reason):
    plan = build_dispatch_plan([item()], {1: lead}, now=DAY)
    entry = plan["items"][0]
    assert entry["status"] == "stopped" and entry["stop_reason"] == reason
    assert entry["send_mode"] == "queued_only"


def test_dispatch_max_attempts_and_recycling_exemption():
    plan = build_dispatch_plan([item()], {1: {"status": "qualified"}},
                               now=DAY, attempts_by_lead={1: 13})
    assert plan["items"][0]["stop_reason"] == "max_attempts"
    # Recycling exists because the lead is lost; opt-out still stops it.
    ok = build_dispatch_plan(
        [item(kind="recycling", channel="whatsapp")],
        {1: {"status": "lost"}}, now=DAY)
    assert ok["items"][0]["status"] == "ready"
    stopped = build_dispatch_plan(
        [item(kind="recycling", channel="whatsapp")],
        {1: {"status": "lost", "opted_out": True}}, now=DAY)
    assert stopped["items"][0]["stop_reason"] == "opted_out"


def test_dispatch_defers_calls_and_quiet_hours_messages():
    plan = build_dispatch_plan(
        [item(), item(id=2, channel="whatsapp"),
         item(id=3, channel="email", approval_status="pending")],
        {1: {"status": "qualified"}}, now=NIGHT)
    by_id = {e["task_id"]: e for e in plan["items"]}
    assert by_id[1]["defer_reason"] == "outside_call_window"
    assert by_id[2]["defer_reason"] == "quiet_hours"
    assert all(e["status"] == "deferred" for e in by_id.values())
    assert by_id[1]["scheduled_at"] == "2027-01-02T03:30:00+00:00"
    day = build_dispatch_plan(
        [item(), item(id=2, approval_status="pending")],
        {1: {"status": "qualified"}}, now=DAY)
    assert [e["status"] for e in day["items"]] == [
        "ready", "awaiting_approval"]
    assert build_dispatch_plan([], {}, now=DAY)["empty_reason"]


def test_planner_max_attempts_caps_cadence():
    lead = {"id": 1, "phone": "9876543210", "status": "qualified"}
    assert planner.stop_reason(lead, attempts=13) == "max_attempts"
    plan = planner.plan_nurturing(lead, DAY, attempts=11)
    assert len(plan["touches"]) == 2
    stopped = planner.plan_nurturing(lead, DAY, attempts=13)
    assert stopped["status"] == "stopped" and stopped["touches"] == []


# ------------------------------------------------------------------- service
@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    Base.metadata.create_all(bind=engine, tables=[
        Tenant.__table__, Lead.__table__, PropertyListing.__table__,
        SiteVisit.__table__, LeadTouch.__table__,
        FollowUpTask.__table__, AuditEvent.__table__,
        EventOutbox.__table__])
    session = sessionmaker(bind=engine)()
    session.add_all([Tenant(id=1, slug="t1", name="One"),
                     Tenant(id=2, slug="t2", name="Two")])
    session.add_all([
        Lead(id=1, tenant_id=1, name="Asha", phone="9876543210",
             source="portal", status="qualified",
             created_at=DAY - timedelta(days=200)),
        Lead(id=2, tenant_id=2, name="Other", phone="9000000003",
             source="portal", status="qualified",
             created_at=DAY - timedelta(days=200)),
    ])
    session.commit()
    yield session
    session.close()


def _task(db, task_id):
    return db.scalar(select(FollowUpTask).where(
        FollowUpTask.id == task_id))


def test_tick_defers_night_call_and_is_idempotent(db):
    enqueue_nurturing(db, 1, 1, start_at=DAY - timedelta(days=2))
    # Step 2 (call, day 2) is due at DAY; run the tick at night IST.
    result = service.run_tick(db, 1, now=NIGHT)
    assert result["status"] == "completed" and result["sent"] is False
    deferred = [e for e in result["dispatch"]["items"]
                if e["status"] == "deferred"]
    assert deferred and all(
        e["scheduled_at"] == "2027-01-02T03:30:00+00:00"
        for e in deferred)
    for entry in deferred:
        task = _task(db, entry["task_id"])
        assert task.status == "pending"  # deferred, never sent/cancelled
    again = service.run_tick(db, 1, now=NIGHT)
    assert again["duplicate"] is True
    assert service.list_run_log(db, 1)["total"] == 1
    # Tenant 2 has no runs and no digest: honest empty states.
    assert service.list_run_log(db, 2)["empty_reason"] == "no_runs_yet"
    assert service.latest_digest(db, 2)["empty_reason"]


def test_tick_cancels_stopped_and_counts_attempts(db):
    enqueue_nurturing(db, 1, 1, start_at=DAY - timedelta(days=1))
    db.get(Lead, 1).status = "won"  # booked/won after queueing
    db.commit()
    result = service.run_tick(db, 1, now=DAY)
    stopped = [e for e in result["dispatch"]["items"]
               if e["status"] == "stopped"]
    assert stopped and stopped[0]["stop_reason"] == "won"
    assert _task(db, stopped[0]["task_id"]).status == "cancelled"
    payload = json.loads(_task(db, stopped[0]["task_id"]).note)
    assert payload["approval_status"] == "cancelled"


def test_tick_reply_queue_reminder_and_queued_digest(db):
    db.add(LeadTouch(tenant_id=1, lead_id=1,
                     last_outbound_at=DAY - timedelta(days=1),
                     last_reply_at=DAY - timedelta(hours=1)))
    prop = PropertyListing(tenant_id=1, title="Skyline", area="Wakad",
                           price=10000000, bhk=3)
    db.add(prop)
    db.flush()
    db.add(SiteVisit(tenant_id=1, lead_id=1, property_id=prop.id,
                     slot_at=EVENING + timedelta(hours=12),
                     status="scheduled"))
    db.commit()
    result = service.run_tick(db, 1, now=EVENING)
    replies = [r for r in result["lead_replies"] if r.get("created")]
    reminders = [r for r in result["visit_reminders"] if r.get("created")]
    assert len(replies) == 1 and replies[0]["kind"] == "lead_reply"
    assert replies[0]["approval_status"] == "pending"
    assert len(reminders) == 1 and reminders[0]["kind"] == "visit_reminder"
    digest = result["owner_digest"]
    assert digest["status"] == "queued" and digest["sent"] is False
    assert digest["counts"]["replies_waiting"] == 1
    assert digest["empty"] is False
    # Next tick (later instant): no duplicate reply/reminder/digest.
    later = service.run_tick(db, 1, now=EVENING + timedelta(minutes=5))
    assert not [r for r in later["lead_replies"] if r.get("created")]
    assert not [r for r in later["visit_reminders"] if r.get("created")]
    assert later["owner_digest"]["duplicate"] is True


def test_honest_empty_digest_and_not_due(db):
    early = service.run_tick(db, 1, now=DAY)  # 10:00 IST < digest hour
    assert early["owner_digest"]["status"] == "not_due"
    result = service.run_tick(db, 1, now=EVENING)
    digest = result["owner_digest"]
    assert digest["status"] == "queued" and digest["empty"] is True
    assert digest["empty_reason"] == "no_activity_today"
    assert "no activity" in digest["text"]


def test_routes_tick_run_log_digest(db, monkeypatch):
    monkeypatch.setattr("app.presales_dispatch.routes.resolve_tenant",
                        lambda user, session, header: 1)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_user] = lambda: User(
        id=9, email="owner@example.com", password_hash="x")
    client = TestClient(app)
    assert client.get("/api/presales/scheduler/run-log").json()[
        "empty_reason"] == "no_runs_yet"
    tick = client.post("/api/presales/scheduler/tick",
                       json={"now": EVENING.isoformat()})
    assert tick.status_code == 200
    assert tick.json()["send_mode"] == "queued_only"
    assert tick.json()["owner_digest"]["sent"] is False
    assert client.get("/api/presales/scheduler/run-log").json()["total"] == 1
    digest = client.get("/api/presales/scheduler/owner-digest").json()
    assert digest["status"] == "queued" and digest["empty"] is True
