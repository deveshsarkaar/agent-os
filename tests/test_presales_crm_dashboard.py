"""Presales P4: CRM write-back (item 8) + sales dashboard (item 9)."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.leads import Lead
from app.models import Agent, AuditEvent, EventOutbox
from app.presales import CrmOutboxEntry
from app.presales import crm
from app.presales.dashboard import build_sales_dashboard
from app.properties import PropertyListing
from app.visits import SiteVisit


def register(client):
    email = "presales-%s@example.com" % uuid.uuid4().hex[:10]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": "Presales Realty", "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return {"Authorization": "Bearer " + body["token"]}, body["tenant_id"]


def seed(client, tenant_id, status="new"):
    with SessionLocal() as db:
        lead = Lead(tenant_id=tenant_id, name="Riya", phone="9876543210",
                    source="portal", status=status)
        agent = Agent(tenant_id=tenant_id, name="Asha", department="sales")
        prop = PropertyListing(tenant_id=tenant_id, title="Skyline 2BHK",
                               area="Vijay Nagar", city="Indore",
                               price=5_000_000, bhk=2)
        db.add_all([lead, agent, prop])
        db.commit()
        return lead.id, agent.id, prop.id


def post_activity(client, headers, **overrides):
    payload = {"kind": "call", "idempotency_key": uuid.uuid4().hex}
    payload.update(overrides)
    return client.post("/api/presales/crm/activities",
                       headers=headers, json=payload)


def test_call_chat_outcome_written_and_queued_not_connected(client):
    headers, tenant_id = register(client)
    lead_id, agent_id, _ = seed(client, tenant_id)
    for kind, extra in (("call", {"channel": "voice", "direction": "outbound"}),
                        ("chat", {"channel": "whatsapp"}),
                        ("outcome", {"outcome": "visit_booked"})):
        resp = post_activity(client, headers, kind=kind, lead_id=lead_id,
                             agent_id=agent_id, summary=kind, **extra)
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["created"] is True
        assert body["crm_sync_status"] == "not_connected"
        assert body["crm_external_id"] == ""
    listed = client.get("/api/presales/crm/activities",
                        headers=headers).json()
    assert listed["total"] == 3 and listed["empty"] is False
    assert {row["kind"] for row in listed["activities"]} == {
        "call", "chat", "outcome"}
    status = client.get("/api/presales/crm/sync-status",
                        headers=headers).json()
    assert status["connected"] is False
    assert status["counts"]["not_connected"] == 3
    drain = client.post("/api/presales/crm/drain", headers=headers).json()
    assert drain["connected"] is False and drain["sent"] == 0
    assert drain["skipped"] == 3
    with SessionLocal() as db:
        audits = db.scalars(select(AuditEvent).where(
            AuditEvent.tenant_id == tenant_id,
            AuditEvent.action == "crm_activity")).all()
        events = db.scalars(select(EventOutbox).where(
            EventOutbox.tenant_id == tenant_id,
            EventOutbox.kind == "crm_activity")).all()
    assert len(audits) == 3 and len(events) == 3


def test_idempotent_replay_writes_nothing_new(client):
    headers, tenant_id = register(client)
    lead_id, _, _ = seed(client, tenant_id)
    key = uuid.uuid4().hex
    first = post_activity(client, headers, lead_id=lead_id,
                          idempotency_key=key).json()
    replay = post_activity(client, headers, lead_id=lead_id,
                           idempotency_key=key).json()
    assert first["created"] is True and replay["created"] is False
    assert replay["id"] == first["id"]
    listed = client.get("/api/presales/crm/activities",
                        headers=headers).json()
    assert listed["total"] == 1


def test_cross_tenant_lead_is_404_and_bad_kind_422(client):
    headers, tenant_id = register(client)
    other_headers, other_tenant = register(client)
    lead_id, _, _ = seed(client, tenant_id)
    resp = post_activity(client, other_headers, lead_id=lead_id)
    assert resp.status_code == 404
    assert post_activity(client, headers, kind="sms").status_code == 422
    # The other tenant sees an honest empty list, not this tenant's rows.
    post_activity(client, headers, lead_id=lead_id)
    listed = client.get("/api/presales/crm/activities",
                        headers=other_headers).json()
    assert listed["total"] == 0 and listed["empty"] is True
    assert other_tenant != tenant_id


class FlakyProvider:
    name = "fake-crm"

    def __init__(self, failures):
        self.failures = failures
        self.calls = []

    def push(self, activity, idempotency_key):
        self.calls.append(idempotency_key)
        if len(self.calls) <= self.failures:
            raise RuntimeError("provider down")
        return "ext-123"


def test_drain_retries_with_backoff_then_sends_once(client):
    headers, tenant_id = register(client)
    lead_id, agent_id, _ = seed(client, tenant_id)
    with SessionLocal() as db:
        activity, entry, created = crm.record_call(
            db, tenant_id, "call-1", lead_id=lead_id, agent_id=agent_id,
            provider_name="fake-crm")
        db.commit()
        assert created and entry.status == "queued"
        provider = FlakyProvider(failures=1)
        now = datetime.now(timezone.utc)
        first = crm.drain_outbox(db, tenant_id, provider=provider, now=now)
        db.commit()
        assert first["failed"] == 1 and first["sent"] == 0
        entry = db.get(CrmOutboxEntry, entry.id)
        assert entry.status == "failed" and entry.attempts == 1
        assert entry.next_attempt_at is not None
        # Not due yet: skipped, provider not called again.
        early = crm.drain_outbox(db, tenant_id, provider=provider, now=now)
        assert early["skipped"] == 1 and len(provider.calls) == 1
        later = now + timedelta(minutes=10)
        second = crm.drain_outbox(db, tenant_id, provider=provider,
                                  now=later)
        db.commit()
        assert second["sent"] == 1
        entry = db.get(CrmOutboxEntry, entry.id)
        assert entry.status == "sent" and entry.external_id == "ext-123"
        assert provider.calls == ["call-1", "call-1"]  # same idempotency key
        # Sent rows are never re-sent.
        third = crm.drain_outbox(db, tenant_id, provider=provider,
                                 now=later + timedelta(days=1))
        assert third["sent"] == 0 and len(provider.calls) == 2
    assert activity.id


def test_drain_dead_after_max_attempts(client):
    _, tenant_id = register(client)
    with SessionLocal() as db:
        _, entry, _ = crm.record_chat(db, tenant_id, "chat-dead",
                                      provider_name="fake-crm")
        db.commit()
        provider = FlakyProvider(failures=99)
        now = datetime.now(timezone.utc)
        for step in range(crm.MAX_ATTEMPTS):
            result = crm.drain_outbox(
                db, tenant_id, provider=provider,
                now=now + timedelta(days=step + 1))
            db.commit()
        assert result["dead"] == 1
        entry = db.get(CrmOutboxEntry, entry.id)
        assert entry.status == "dead"
        assert entry.attempts == crm.MAX_ATTEMPTS
        assert "provider down" in entry.last_error


def test_record_outcome_requires_outcome(client):
    _, tenant_id = register(client)
    with SessionLocal() as db:
        with pytest.raises(crm.ValidationError):
            crm.record_outcome(db, tenant_id, "o-1", outcome="")


def test_dashboard_empty_states(client):
    headers, _ = register(client)
    body = client.get("/api/presales/dashboard", headers=headers).json()
    assert body["empty"] is True
    assert body["pipeline"]["total"] == 0
    assert body["pipeline"]["empty"] is True
    assert body["pipeline"]["win_rate"] is None
    assert [s["count"] for s in body["pipeline"]["stages"]] == [0] * 7
    assert body["site_visits"]["empty"] is True
    assert body["site_visits"]["completion_rate"] is None
    assert body["agent_performance"]["empty"] is True
    assert body["crm_sync"]["connected"] is False


def test_dashboard_aggregates_are_tenant_scoped(client):
    headers, tenant_id = register(client)
    lead_id, agent_id, prop_id = seed(client, tenant_id, status="qualified")
    seed(client, tenant_id, status="won")
    seed(client, tenant_id, status="lost")
    other_headers, other_tenant = register(client)
    seed(client, other_tenant, status="won")
    with SessionLocal() as db:
        slot = datetime.now(timezone.utc) + timedelta(days=1)
        db.add_all([
            SiteVisit(tenant_id=tenant_id, lead_id=lead_id,
                      property_id=prop_id, slot_at=slot,
                      status="scheduled"),
            SiteVisit(tenant_id=tenant_id, lead_id=lead_id,
                      property_id=prop_id,
                      slot_at=slot - timedelta(days=2), status="completed"),
            SiteVisit(tenant_id=tenant_id, lead_id=lead_id,
                      property_id=prop_id,
                      slot_at=slot - timedelta(days=3), status="no_show"),
        ])
        crm.record_call(db, tenant_id, "d-call", lead_id=lead_id,
                        agent_id=agent_id, outcome="connected")
        crm.record_chat(db, tenant_id, "d-chat", lead_id=lead_id,
                        agent_id=agent_id)
        db.commit()
        body = build_sales_dashboard(db, tenant_id, days=30)
    assert body["empty"] is False
    stages = {s["stage"]: s["count"] for s in body["pipeline"]["stages"]}
    assert stages["qualified"] == 1 and stages["won"] == 1
    assert body["pipeline"]["total"] == 3
    assert body["pipeline"]["win_rate"] == 0.5
    visits = body["site_visits"]
    assert visits["total"] == 3 and visits["upcoming"] == 1
    assert visits["by_status"]["completed"] == 1
    assert visits["completion_rate"] == 0.5
    assert visits["no_show_rate"] == 0.5
    agents = [a for a in body["agent_performance"]["agents"]
              if a["agent_id"] == agent_id]
    assert agents and agents[0]["calls"] == 1 and agents[0]["chats"] == 1
    assert agents[0]["outcomes"] == 1 and agents[0]["activities"] == 2
    assert body["crm_sync"]["counts"]["not_connected"] == 2
    # API serves the same view-model; other tenant does not see these rows.
    api = client.get("/api/presales/dashboard?days=7",
                     headers=headers).json()
    assert api["window_days"] == 7 and api["pipeline"]["total"] == 3
    other = client.get("/api/presales/dashboard",
                       headers=other_headers).json()
    assert other["pipeline"]["total"] == 1
    assert other["site_visits"]["total"] == 0
