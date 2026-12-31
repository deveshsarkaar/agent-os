"""P2 presales items 3+5+6: 90-day nurturing, cold outreach, recycling.

Everything queued/approval-gated: these tests pin that planning and
queueing never send, stop conditions cancel, cold outreach needs a
fresh reason, and recycling respects launch match + cooldown + dedupe.
"""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.followup import FollowUpTask
from app.leads import Lead
from app.models import AuditEvent, Tenant, User
from app.presales_nurturing import planner, service
from app.presales_nurturing.routes import router
from app.properties import PropertyListing
from app.security import current_user
from app.visits import SiteVisit

NOW = datetime(2027, 1, 1, tzinfo=timezone.utc)
LAUNCH = {"id": "L1", "name": "Skyline Heights", "locality": "Wakad",
          "bhk": 3, "budget_min": 8000000, "budget_max": 12000000,
          "property_type": "flat"}


def lead(**kw):
    base = {"id": 1, "phone": "9876543210", "status": "qualified"}
    base.update(kw)
    return base


# ------------------------------------------------------------- item 3
def test_cadence_is_90_days_across_call_whatsapp_email():
    plan = planner.plan_nurturing(lead(), NOW)
    assert plan["status"] == "active" and plan["cadence_days"] == 90
    days = [t["day"] for t in plan["touches"]]
    assert days == sorted(days) and days[0] >= 1 and days[-1] == 90
    assert {t["channel"] for t in plan["touches"]} == {
        "call", "whatsapp", "email"}
    for touch in plan["touches"]:
        assert touch["template_key"] and touch["reason"]
        assert touch["goal"] == "visit_booked"
        assert touch["approval_status"] == "pending"
        assert touch["send_mode"] == "queued_only"
    assert plan["touches"][0]["due_at"] == (
        NOW + timedelta(days=days[0])).isoformat()


@pytest.mark.parametrize("overrides,reason", [
    ({"status": "visit_booked"}, "visit_booked"),
    ({"visit_booked": True}, "visit_booked"),
    ({"opted_out": True}, "opted_out"),
    ({"status": "lost"}, "lost"),
    ({"status": "won"}, "won"),
])
def test_stop_conditions_yield_honest_empty_plan(overrides, reason):
    plan = planner.plan_nurturing(lead(**overrides), NOW)
    assert plan["status"] == "stopped" and plan["stop_reason"] == reason
    assert plan["touches"] == [] and plan["empty_reason"]
    assert planner.next_due_touch(plan, NOW + timedelta(days=365)) is None


def test_next_due_touch_and_mid_cadence_stop():
    plan = planner.plan_nurturing(lead(), NOW)
    assert planner.next_due_touch(plan, NOW) is None
    due = planner.next_due_touch(plan, NOW + timedelta(days=1))
    assert due["step"] == 1
    assert planner.next_due_touch(
        plan, NOW + timedelta(days=3), completed_steps=[1])["step"] == 2
    stopped = planner.apply_stop_event(plan, "visit_booked")
    assert stopped["status"] == "stopped"
    assert all(t["approval_status"] == "cancelled"
               for t in stopped["touches"])
    with pytest.raises(ValueError):
        planner.apply_stop_event(plan, "maybe_later")


def test_graph_interface_pattern_without_langgraph():
    graph = planner.build_presales_graph()
    state = graph.invoke({"lead": lead(), "start_at": NOW})
    assert state["stop_reason"] is None
    assert len(state["queue"]) == len(planner.CADENCE)
    assert state["send_mode"] == "queued_only"
    stopped = graph.invoke({"lead": lead(opted_out=True), "start_at": NOW})
    assert stopped["queue"] == []
    bad = planner.NurtureGraph()
    bad.add_node("a", lambda s: {})
    with pytest.raises(planner.GraphError):
        bad.add_node("a", lambda s: {})
    bad.add_edge("a", "missing")
    bad.set_entry_point("a")
    with pytest.raises(planner.GraphError):
        bad.compile()


# ------------------------------------------------------------- item 5
def test_cold_outreach_requires_fresh_reason_hook():
    with pytest.raises(ValueError):
        planner.build_cold_campaign([], "just_checking_in", "hello")
    with pytest.raises(ValueError):
        planner.build_cold_campaign([], "new_launch", "  ")


def test_cold_campaign_eligibility_dedupe_and_skips():
    old = NOW - timedelta(days=180)
    leads = [
        lead(id=1, last_contact_at=old),
        lead(id=2, phone="+91 98765 43210", last_contact_at=old),  # dup
        lead(id=3, phone="9000000003", last_contact_at=NOW),  # not cold
        lead(id=4, phone="9000000004", opted_out=True, last_contact_at=old),
        lead(id=5, phone="9000000005", status="lost", last_contact_at=old),
        lead(id=6, phone="", last_contact_at=old),  # unreachable
        lead(id=7, phone="9000000007", status="visit_booked",
             last_contact_at=old),
    ]
    result = planner.build_cold_campaign(
        leads, "new_launch", "Skyline Heights launched in Wakad", now=NOW)
    assert [q["lead_id"] for q in result["queue"]] == [1]
    assert result["queue"][0]["approval_status"] == "pending"
    assert result["queue"][0]["reason"].startswith("Skyline Heights")
    reasons = {s["lead_id"]: s["reason"] for s in result["skipped"]}
    assert reasons == {2: "duplicate", 3: "not_cold_yet",
                       4: "stopped:opted_out", 5: "stopped:lost",
                       6: "unreachable_on_whatsapp",
                       7: "stopped:visit_booked"}
    empty = planner.build_cold_campaign([], "price_drop", "prices fell",
                                        now=NOW)
    assert empty["queue"] == [] and empty["empty_reason"]


# ------------------------------------------------------------- item 6
def test_recycling_match_cooldown_dedupe_and_pool_rules():
    prefs = {"locality": "wakad", "bhk": 3, "budget": 10000000,
             "property_type": "flat"}
    leads = [
        lead(id=1, status="lost", **prefs),
        lead(id=2, phone="+91 98765 43210", status="lost", **prefs),  # dup
        lead(id=3, phone="9000000003", status="no_response",
             locality="Wakad"),
        lead(id=4, phone="9000000004", status="lost", locality="Baner"),
        lead(id=5, phone="9000000005", status="qualified", **prefs),
        lead(id=6, phone="9000000006", status="lost", opted_out=True,
             **prefs),
        lead(id=7, phone="9000000007", status="lost",
             last_recycled_at=NOW - timedelta(days=5), **prefs),
        lead(id=8, phone="9000000008", status="won", **prefs),
    ]
    result = planner.build_recycling_pool(leads, LAUNCH, now=NOW)
    assert [q["lead_id"] for q in result["queue"]] == [1, 3]
    top = result["queue"][0]
    assert top["score"] == 100 and "locality:Wakad" in top["match_reasons"]
    assert top["approval_status"] == "pending"
    reasons = {s["lead_id"]: s["reason"] for s in result["skipped"]}
    assert reasons[2] == "duplicate" and reasons[4] == "launch_mismatch"
    assert reasons[5].startswith("not_recyclable")
    assert reasons[6] == "stopped:opted_out"
    assert reasons[7] == "in_cooldown"
    assert reasons[8].startswith("not_recyclable")
    with pytest.raises(ValueError):
        planner.build_recycling_pool(leads, {"name": ""}, now=NOW)
    empty = planner.build_recycling_pool([], LAUNCH, now=NOW)
    assert empty["queue"] == [] and empty["empty_reason"]


# ------------------------------------------------------- queue service
@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    Base.metadata.create_all(bind=engine, tables=[
        Tenant.__table__, User.__table__, Lead.__table__,
        PropertyListing.__table__, SiteVisit.__table__,
        FollowUpTask.__table__, AuditEvent.__table__])
    session = sessionmaker(bind=engine)()
    session.add_all([Tenant(id=1, slug="t1", name="One"),
                     Tenant(id=2, slug="t2", name="Two")])
    session.add_all([
        Lead(id=1, tenant_id=1, name="Asha", phone="9876543210",
             source="portal", status="qualified", budget=10000000,
             created_at=NOW - timedelta(days=200)),
        Lead(id=2, tenant_id=1, name="Bala", phone="9000000002",
             source="portal", status="lost", budget=10000000,
             created_at=NOW - timedelta(days=200)),
        Lead(id=3, tenant_id=2, name="Other", phone="9000000003",
             source="portal", status="qualified",
             created_at=NOW - timedelta(days=200)),
    ])
    session.commit()
    yield session
    session.close()


def test_enqueue_nurturing_is_idempotent_and_approval_gated(db):
    result = service.enqueue_nurturing(db, 1, 1, start_at=NOW)
    assert len(result["queued"]) == len(planner.CADENCE)
    assert all(q["approval_status"] == "pending"
               and q["send_mode"] == "queued_only"
               for q in result["queued"])
    again = service.enqueue_nurturing(db, 1, 1, start_at=NOW)
    assert again["duplicates"] == len(planner.CADENCE)
    queue = service.list_queue(db, 1, kind="nurture")
    assert queue["total"] == len(planner.CADENCE)
    # Another tenant sees an honest empty queue, not tenant 1's items.
    assert service.list_queue(db, 2)["empty_reason"] == "queue_empty"
    with pytest.raises(service.NotFoundError):
        service.enqueue_nurturing(db, 2, 1, start_at=NOW)


def test_enqueue_stopped_lead_queues_nothing(db):
    result = service.enqueue_nurturing(
        db, 1, 1, start_at=NOW, overrides={"opted_out": True})
    assert result["status"] == "stopped" and result["queued"] == []
    assert service.list_queue(db, 1)["total"] == 0


def test_cold_and_recycling_enqueue_then_decide(db):
    cold = service.enqueue_cold_campaign(
        db, 1, "new_launch", "Skyline Heights launched in Wakad", now=NOW)
    assert [q["lead_id"] for q in cold["queued"]] == [1]  # lost -> recycle
    recycled = service.enqueue_recycling(
        db, 1, LAUNCH, now=NOW,
        preferences={2: {"locality": "Wakad", "bhk": 3,
                         "property_type": "flat"}})
    assert [q["lead_id"] for q in recycled["queued"]] == [2]
    # Recycling queueing must not resurrect the terminal lead status.
    assert db.get(Lead, 2).status == "lost"

    cold_id = cold["queued"][0]["id"]
    approved = service.decide_queue_item(db, 1, cold_id, "approve")
    assert approved["approval_status"] == "approved"
    assert approved["status"] == "pending"  # approved != sent
    with pytest.raises(service.ValidationError):
        service.decide_queue_item(db, 1, cold_id, "approve")
    rejected = service.decide_queue_item(
        db, 1, recycled["queued"][0]["id"], "reject")
    assert rejected["approval_status"] == "rejected"
    assert rejected["status"] == "cancelled"
    with pytest.raises(service.NotFoundError):
        service.decide_queue_item(db, 2, cold_id, "reject")


def test_approve_rechecks_stop_conditions(db):
    result = service.enqueue_nurturing(db, 1, 1, start_at=NOW)
    task_id = result["queued"][0]["id"]
    db.get(Lead, 1).status = "visit_booked"
    db.commit()
    decided = service.decide_queue_item(db, 1, task_id, "approve")
    assert decided["approval_status"] == "cancelled"
    assert decided["stop_reason"] == "visit_booked"
    assert decided["status"] == "cancelled"


# ---------------------------------------------------------------- routes
def test_routes_queue_only_and_tenant_scoped(db, monkeypatch):
    monkeypatch.setattr("app.presales_nurturing.routes.resolve_tenant",
                        lambda user, session, header: 1)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_user] = lambda: User(
        id=9, email="owner@example.com", password_hash="x")
    client = TestClient(app)

    cadence = client.get("/api/presales/cadence")
    assert cadence.status_code == 200
    assert cadence.json()["cadence_days"] == 90
    assert client.get("/api/presales/queue").json()["empty_reason"]

    created = client.post("/api/presales/nurturing/enqueue",
                          json={"lead_id": 1,
                                "start_at": NOW.isoformat()})
    assert created.status_code == 201
    assert len(created.json()["queued"]) == len(planner.CADENCE)

    bad_hook = client.post("/api/presales/cold-outreach/enqueue",
                           json={"hook": "just_checking_in",
                                 "fresh_reason": "hello"})
    assert bad_hook.status_code == 422
    missing = client.post("/api/presales/nurturing/enqueue",
                          json={"lead_id": 999})
    assert missing.status_code == 404

    queue = client.get("/api/presales/queue",
                       params={"kind": "nurture"}).json()
    assert queue["total"] == len(planner.CADENCE)
    decided = client.post(
        "/api/presales/queue/%d/decide" % queue["queue"][0]["id"],
        json={"decision": "approve"})
    assert decided.json()["approval_status"] == "approved"
    assert decided.json()["send_mode"] == "queued_only"
