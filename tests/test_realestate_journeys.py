"""Journeys e2e: every persona driven through the existing services,
with the journey view checked at each state (no dead ends, honest KPI).
"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.leads import Lead
from app.leads.status import set_status
from app.models import Tenant
from app.properties import service as properties
from app.realestate import builder, journeys, nri, partners, rentals
from app.realestate.common import NotFoundError, ValidationError, ensure_schema
from app.visits import service as visits

KYC = {"pan_last4": "234F", "id_proof_type": "aadhaar",
       "id_proof_last4": "9012", "bank_account_last4": "3456",
       "ifsc": "HDFC0001234", "agreement_signed": True}


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    with Session(engine) as session:
        ensure_schema(session)
        session.add_all([Tenant(id=1, slug="a", name="A"),
                         Tenant(id=2, slug="b", name="B")])
        session.commit()
        yield session


def view(db, kind, entity_id, tenant=1):
    result = journeys.journey_view(db, tenant, kind, entity_id)
    assert result["next_actions"] or result["terminal"]
    if result["terminal"]:
        assert result["terminal_reason"]
    return result


def make_lead(db, phone="9876543210"):
    lead = Lead(tenant_id=1, name="Buyer", phone=phone, source="99acres",
                message="3BHK chahiye", budget=9000000)
    db.add(lead)
    db.commit()
    return lead


def make_property(db):
    return properties.create_property(db, 1, {
        "title": "3BHK Vijay Nagar", "area": "Vijay Nagar",
        "city": "Indore", "price": 8500000, "bhk": 3})


def test_catalog_has_all_seven_journeys_and_no_dead_ends():
    catalog = journeys.catalog()
    assert set(catalog["journeys"]) == {
        "buyer", "seller", "landlord", "tenant", "builder",
        "channel_partner", "nri"}
    assert catalog["dead_ends"] == []
    assert journeys.validate_no_dead_ends() == []


def test_buyer_journey_e2e_to_won(db):
    lead = make_lead(db)
    prop = make_property(db)
    assert view(db, "buyer", lead.id)["state"] == "new"
    for target in ("contacted", "qualified"):
        set_status(db, lead, target)
        db.commit()
        assert view(db, "buyer", lead.id)["state"] == target
    slot = datetime.now(timezone.utc) + timedelta(days=2)
    visit = visits.book_visit(db, 1, lead.id, prop.id, slot)
    set_status(db, lead, "visit_booked")
    db.commit()
    assert view(db, "buyer", lead.id)["facts"]["site_visits"] == 1
    visits.record_outcome(db, 1, visit.id, "completed")
    set_status(db, lead, "negotiation")
    db.commit()
    set_status(db, lead, "won")
    db.commit()
    final = view(db, "buyer", lead.id)
    assert final["terminal"] and final["terminal_reason"] == "deal_closed_won"


def test_seller_journey_e2e_to_sold(db):
    lead = make_lead(db)
    prop = make_property(db)
    assert view(db, "seller", prop.id)["state"] == "listed"
    slot = datetime.now(timezone.utc) + timedelta(days=1)
    visit = visits.book_visit(db, 1, lead.id, prop.id, slot)
    assert view(db, "seller", prop.id)["state"] == "visit_scheduled"
    visits.record_outcome(db, 1, visit.id, "no_show")
    assert view(db, "seller", prop.id)["state"] == "listed"
    properties.update_property(db, 1, prop.id, {"status": "sold"})
    final = view(db, "seller", prop.id)
    assert final["terminal"] and final["terminal_reason"] == "property_sold"


def test_landlord_and_tenant_journey_e2e(db):
    lease = rentals.create_lease(db, 1, {
        "property_ref": "Flat 4B", "landlord_name": "Owner",
        "tenant_name": "Tenant", "monthly_rent": 25000,
        "start_date": "2027-01-01", "end_date": "2027-12-31"})
    assert view(db, "landlord", lease.id)["state"] == "draft"
    assert view(db, "tenant", lease.id)["state"] == "not_started"
    with pytest.raises(ValidationError):  # verification gate holds
        rentals.set_lease_status(db, 1, lease.id, "active")
    items = {item: "verified" for item in
             ("id_proof", "address_proof", "income_proof",
              "police_verification", "references", "photo")}
    rentals.update_verification(db, 1, lease.id, items)
    assert view(db, "tenant", lease.id)["state"] == "verified"
    rentals.set_lease_status(db, 1, lease.id, "active")
    assert view(db, "tenant", lease.id)["state"] == "residing"
    invoices = rentals.generate_rent_schedule(db, 1, lease.id)
    rentals.pay_rent(db, 1, invoices[0].id, {"amount": invoices[0].amount})
    rentals.set_lease_status(db, 1, lease.id, "notice")
    assert view(db, "landlord", lease.id)["state"] == "notice"
    rentals.set_lease_status(db, 1, lease.id, "ended")
    assert view(db, "landlord", lease.id)["terminal"]
    assert view(db, "tenant", lease.id)["terminal_reason"] == "tenancy_ended"


def test_builder_journey_e2e(db):
    project = builder.create_project(db, 1, {
        "builder_name": "Skyline", "name": "Heights", "city": "Indore",
        "status": "launching"})
    assert view(db, "builder", project.id)["state"] == "launching"
    unit = builder.create_unit(db, 1, project.id, {
        "unit_code": "A-501", "bhk": 3, "carpet_sqft": 1200})
    sheet = builder.create_price_sheet(db, 1, project.id,
                                       {"base_rate_per_sqft": 7000})
    builder.publish_price_sheet(db, 1, sheet.id)
    builder.update_project(db, 1, project.id,
                           {"status": "under_construction"})
    builder.set_unit_status(db, 1, unit.id, "blocked")
    builder.set_unit_status(db, 1, unit.id, "booked")
    builder.set_unit_status(db, 1, unit.id, "sold")
    builder.update_project(db, 1, project.id, {"status": "ready"})
    result = view(db, "builder", project.id)
    assert result["state"] == "ready"
    assert result["facts"]["units_by_status"] == {"sold": 1}
    assert result["facts"]["published_price_sheets"] == 1
    builder.update_project(db, 1, project.id, {"status": "archived"})
    assert view(db, "builder", project.id)["terminal"]


def test_channel_partner_journey_e2e(db):
    partner = partners.create_partner(db, 1, {
        "name": "Ramesh", "phone": "9876543210", "city": "Indore"})
    assert view(db, "channel_partner", partner.id)["state"] == "applied"
    partners.update_partner(db, 1, partner.id, dict(KYC))
    assert view(db, "channel_partner", partner.id)["state"] == "kyc_pending"
    partners.set_partner_status(db, 1, partner.id, "approve")
    assert view(db, "channel_partner", partner.id)["state"] == "approved"
    commission = partners.create_commission(db, 1, {
        "partner_id": partner.id, "sale_value": 10000000})
    for target in ("invoiced", "due", "paid"):
        partners.set_commission_status(db, 1, commission.id, target)
    partners.set_partner_status(db, 1, partner.id, "suspend")
    suspended = view(db, "channel_partner", partner.id)
    assert suspended["terminal"]
    assert "reinstate_partner" in suspended["next_actions"]
    partners.set_partner_status(db, 1, partner.id, "reinstate")
    assert view(db, "channel_partner", partner.id)["state"] == "approved"


def test_nri_journey_e2e(db):
    reply = nri.queue_reply(db, 1, {
        "lead_ref": "NRI-1", "name": "Arjun", "phone": "+1 415 555 0132",
        "timezone": "Asia/Dubai", "message": "Brochure bhej dijiye",
        "now": "2027-01-15T20:00:00+00:00", "idempotency_key": "j-nri-1"})
    assert view(db, "nri", reply.id)["state"] == "queued"
    nri.mark_due_replies_ready(
        db, 1, datetime(2027, 1, 16, 6, 0, tzinfo=timezone.utc))
    ready = view(db, "nri", reply.id)
    assert ready["state"] == "ready"
    assert "approve_and_queue_send" in ready["next_actions"]
    nri.set_reply_status(db, 1, reply.id, "cancelled")
    assert view(db, "nri", reply.id)["terminal"]


def test_kpis_honest_empty_then_real(db):
    empty = journeys.journey_kpis(db, 1)
    assert empty["buyer"]["total"] == 0
    assert empty["buyer"]["win_rate"]["value"] is None
    assert empty["buyer"]["win_rate"]["empty_reason"] == "no_closed_leads_yet"
    assert empty["seller"]["sold_rate"]["empty_reason"] == "no_listings_yet"
    assert empty["builder"]["unit_sold_rate"]["value"] is None
    lead = make_lead(db)
    set_status(db, lead, "lost")
    db.commit()
    prop = make_property(db)
    properties.update_property(db, 1, prop.id, {"status": "sold"})
    kpis = journeys.journey_kpis(db, 1)
    assert kpis["buyer"]["win_rate"] == {
        "value": 0.0, "numerator": 0, "denominator": 1,
        "empty_reason": None}
    assert kpis["seller"]["sold_rate"]["value"] == 1.0
    # Tenant isolation: tenant 2 sees its own honest empty state.
    assert journeys.journey_kpis(db, 2)["buyer"]["total"] == 0
    with pytest.raises(NotFoundError):
        journeys.journey_view(db, 2, "buyer", lead.id)
    with pytest.raises(ValidationError):
        journeys.journey_view(db, 1, "alien", lead.id)
