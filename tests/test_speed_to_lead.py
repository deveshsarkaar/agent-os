"""Speed-to-lead e2e: intake -> enrich/score/route -> queues ->
attempt/fallback -> visit/calendar/reminders -> CRM -> dashboard.
Queue-only: approval never sends, adapters honestly not_connected.
"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import RLS_TENANT_TABLES
from app.leads import Lead
from app.models import Tenant
from app.properties import service as properties
from app.realestate import partners
from app.speed_to_lead import QueueItem, service
from app.speed_to_lead.service import NotFoundError, ValidationError

NOW = datetime(2027, 1, 15, 10, 0, tzinfo=timezone.utc)
KYC = {"pan_last4": "234F", "id_proof_type": "aadhaar",
       "id_proof_last4": "9012", "bank_account_last4": "3456",
       "ifsc": "HDFC0001234", "agreement_signed": True}


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    with Session(engine) as session:
        service.ensure_schema(session)
        session.add_all([Tenant(id=1, slug="a", name="A"),
                         Tenant(id=2, slug="b", name="B")])
        session.commit()
        yield session


def payload(**over):
    body = {"source": "99acres", "external_lead_id": "99A-77",
            "name": "Rohit", "phone": "98765 43210",
            "email": "rohit@example.com", "property_ref": "Godrej Woods",
            "configuration": "3BHK", "locality": "Vijay Nagar",
            "city": "Indore", "budget_max": 9000000,
            "message": "Site visit jaldi chahiye, price batao"}
    body.update(over)
    return body


def items(db, chain, kind=None):
    rows = db.scalars(select(QueueItem).where(
        QueueItem.speed_lead_id == chain.id).order_by(QueueItem.id)).all()
    return [r for r in rows if kind is None or r.kind == kind]


def test_intake_enrich_score_route_and_queues(db):
    partner = partners.create_partner(db, 1, dict(
        KYC, name="Partner", phone="9000000001", city="Indore",
        territories=["Indore:Vijay Nagar"]))
    partners.set_partner_status(db, 1, partner.id, "approve")
    chain, duplicate = service.intake_lead(db, 1, payload(), now=NOW)
    assert duplicate is False
    view = service.chain_dict(db, chain)
    assert view["band"] == "hot" and view["score"] >= 70
    assert view["enrichment"]["language"] == "hinglish"
    assert view["routing"]["assignee_kind"] == "channel_partner"
    assert view["routing"]["partner_id"] == partner.id
    kinds = [item["kind"] for item in view["queue"]]
    assert kinds == ["whatsapp_agent", "voice_call", "crm_writeback"]
    for item in view["queue"]:  # approval-gated, never sent
        assert item["status"] == "pending_approval"
        assert item["approval_status"] == "pending"
        assert item["send_mode"] == "queued_only"
        assert item["adapter_status"] == "not_connected"
    assert chain.sla_due_at.replace(tzinfo=timezone.utc) == \
        NOW + timedelta(minutes=5)


def test_intake_idempotent_and_tenant_scoped(db):
    chain, _ = service.intake_lead(db, 1, payload(), now=NOW)
    again, duplicate = service.intake_lead(db, 1, payload(), now=NOW)
    assert duplicate is True and again.id == chain.id
    assert again.times_seen == 2
    assert len(items(db, chain)) == 3  # nothing queued twice
    other, dup2 = service.intake_lead(db, 2, payload(), now=NOW)
    assert dup2 is False and other.tenant_id == 2
    with pytest.raises(NotFoundError):
        service.decide_item(db, 2, items(db, chain)[0].id, "approve")
    with pytest.raises(ValidationError):
        service.intake_lead(db, 1, {"source": "webhook"}, now=NOW)


def test_no_partner_routes_to_sales_queue_honestly(db):
    chain, _ = service.intake_lead(
        db, 1, payload(source="website", external_lead_id=None), now=NOW)
    routing = service.chain_dict(db, chain)["routing"]
    assert routing["assignee_kind"] == "sales_queue"
    assert "no approved partner" in routing["reason"]


def test_attempt_requires_approval_then_fallback_chain(db):
    chain, _ = service.intake_lead(db, 1, payload(), now=NOW)
    voice = items(db, chain, "voice_call")[0]
    with pytest.raises(ValidationError):  # not approved yet
        service.record_attempt(db, 1, voice.id, "no_answer", now=NOW)
    service.decide_item(db, 1, voice.id, "approve", "owner")
    done = service.record_attempt(db, 1, voice.id, "no_answer",
                                  now=NOW + timedelta(minutes=3))
    assert done.status == "done" and done.outcome == "no_answer"
    kinds = [r.kind for r in items(db, chain)]
    assert "whatsapp_fallback" in kinds
    assert kinds.count("voice_call") == 2  # retry attempt 2 queued
    assert kinds.count("crm_writeback") == 2
    fallback = items(db, chain, "whatsapp_fallback")[0]
    assert fallback.status == "pending_approval"
    service.decide_item(db, 1, fallback.id, "approve", "owner")
    service.record_attempt(db, 1, fallback.id, "interested",
                           now=NOW + timedelta(minutes=20))
    lead = db.scalar(select(Lead).where(Lead.id == chain.lead_id))
    assert lead.status == "contacted"
    assert service.chain_dict(db, chain)["status"] == "contacted"


def test_opt_out_cancels_pending_and_closes(db):
    chain, _ = service.intake_lead(db, 1, payload(), now=NOW)
    whatsapp = items(db, chain, "whatsapp_agent")[0]
    service.decide_item(db, 1, whatsapp.id, "approve", "owner")
    service.record_attempt(db, 1, whatsapp.id, "opted_out", now=NOW)
    view = service.chain_dict(db, chain)
    assert view["status"] == "closed_opted_out"
    outbound = [i for i in view["queue"]
                if i["kind"] != "crm_writeback"
                and i["status"] in ("pending_approval", "approved")]
    assert outbound == []  # CRM write-back of the opt-out still queues
    lead = db.scalar(select(Lead).where(Lead.id == chain.lead_id))
    assert lead.status == "lost"


def test_site_visit_calendar_reminders_crm_and_dashboard(db):
    empty = service.dashboard(db, 1)
    assert empty["total_leads"] == 0
    assert empty["speed_to_lead"]["avg_seconds_to_first_attempt"] is None
    assert empty["speed_to_lead"]["empty_reason"] == "no_attempts_yet"
    chain, _ = service.intake_lead(db, 1, payload(), now=NOW)
    prop = properties.create_property(db, 1, {
        "title": "3BHK", "area": "Vijay Nagar", "city": "Indore",
        "price": 8500000, "bhk": 3})
    slot = datetime.now(timezone.utc) + timedelta(days=2)
    result = service.book_site_visit(db, 1, chain.id, prop.id, slot)
    assert result["visit_id"]
    kinds = [r.kind for r in items(db, chain)]
    assert "calendar_hold" in kinds and kinds.count("reminder") == 2
    lead = db.scalar(select(Lead).where(Lead.id == chain.lead_id))
    assert lead.status == "visit_booked"
    dash = service.dashboard(db, 1)
    assert dash["total_leads"] == 1 and dash["visits_booked"] == 1
    assert dash["by_band"] == {"hot": 1}
    assert dash["crm_writeback_pending"] == 2
    assert dash["adapters"]["voice"]["status"] == "not_connected"
    assert dash["send_mode"] == "queued_only"


def test_jev_capped_and_gemini_optional(db):
    chain, _ = service.intake_lead(
        db, 1, payload(source="website", external_lead_id=None,
                       phone="9000000002", message="hello",
                       budget_max=None, locality="", city="",
                       configuration="", property_ref=""),
        now=NOW, jev_scorer=lambda enrichment: 999,
        gemini_enricher=lambda p: {"gemini_note": "injected"})
    view = service.chain_dict(db, chain)
    assert "jev_capped:+10" in view["score_reasons"]
    assert view["score"] == 35  # 25 phone + 10 capped Jev, nothing else
    assert view["enrichment"]["enrichment_source"] == \
        "deterministic+gemini"
    assert service.voice_adapter_status("vapi")["status"] == \
        "not_connected"


def test_new_tables_are_rls_registered():
    assert "stl_leads" in RLS_TENANT_TABLES
    assert "stl_queue_items" in RLS_TENANT_TABLES
