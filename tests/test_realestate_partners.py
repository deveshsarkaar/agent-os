"""M4 channel partners: KYC/approval, distribution, commissions."""
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Tenant
from app.realestate import partners
from app.realestate.common import (
    NotFoundError, ValidationError, ensure_schema, list_reminders,
)

KYC = {"pan_last4": "234F", "id_proof_type": "aadhaar",
       "id_proof_last4": "9012", "bank_account_last4": "3456",
       "ifsc": "HDFC0001234", "agreement_signed": True,
       "rera_agent_id": "A-IND-26-77"}


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    with Session(engine) as session:
        ensure_schema(session)
        session.add_all([Tenant(id=1, slug="a", name="A"),
                         Tenant(id=2, slug="b", name="B")])
        session.commit()
        yield session


def make_partner(db, phone, *, approve=True, tenant=1, **over):
    fields = {"name": "Partner " + phone[-4:], "phone": phone,
              "city": "Indore", "commission_bps": 200}
    fields.update(KYC)
    fields.update(over)
    row = partners.create_partner(db, tenant, fields)
    if approve:
        row = partners.set_partner_status(db, tenant, row.id, "approve")
    return row


def test_onboarding_kyc_gate_and_approval(db):
    row = partners.create_partner(db, 1, {
        "name": "Ramesh", "phone": "98765 43210",
        "email": "Ramesh@Example.com", "territories": ["Indore:Vijay Nagar"]})
    assert row.phone == "+919876543210"
    assert row.email == "ramesh@example.com"
    assert row.status == "applied"
    assert partners.kyc_complete(row) is False
    with pytest.raises(ValidationError, match="KYC incomplete"):
        partners.set_partner_status(db, 1, row.id, "approve")
    row = partners.update_partner(db, 1, row.id, dict(KYC))
    assert row.status == "kyc_pending"
    assert partners.partner_dict(row)["kyc_checklist"]["bank"] is True
    row = partners.set_partner_status(db, 1, row.id, "approve")
    assert row.status == "approved" and row.approved_at is not None
    assert partners.set_partner_status(db, 1, row.id, "approve").status == "approved"
    # Suspend / reinstate round-trip.
    partners.set_partner_status(db, 1, row.id, "suspend")
    assert partners.set_partner_status(db, 1, row.id, "reinstate").status == "approved"
    with pytest.raises(ValidationError):
        partners.set_partner_status(db, 1, row.id, "reject", "bad fit")


def test_partner_validation_and_duplicates(db):
    with pytest.raises(ValidationError):
        partners.create_partner(db, 1, {"name": "X", "phone": "123"})
    with pytest.raises(ValidationError):
        partners.create_partner(db, 1, {"name": "X", "phone": "9876543210",
                                        "ifsc": "HDFC123"})
    with pytest.raises(ValidationError):
        partners.create_partner(db, 1, {"name": "X", "phone": "9876543210",
                                        "pan_last4": "ABCDE1234F"})  # full PAN refused
    with pytest.raises(ValidationError):
        partners.create_partner(db, 1, {"name": "X", "phone": "9876543210",
                                        "gstin": "not-a-gstin"})
    make_partner(db, "9876543210", approve=False)
    with pytest.raises(ValidationError, match="already exists"):
        partners.create_partner(db, 1, {"name": "Y", "phone": "+91 98765 43210"})
    # Same phone under another tenant is fine.
    other = make_partner(db, "9876543210", tenant=2)
    assert other.tenant_id == 2
    with pytest.raises(NotFoundError):
        partners.get_partner(db, 2, 1)


def test_reject_requires_reason(db):
    row = partners.create_partner(db, 1, {"name": "X", "phone": "9000000001"})
    with pytest.raises(ValidationError):
        partners.set_partner_status(db, 1, row.id, "reject")
    row = partners.set_partner_status(db, 1, row.id, "reject", "no RERA")
    assert row.status == "rejected" and row.rejection_reason == "no RERA"
    # A rejected partner can complete KYC and be approved later.
    partners.update_partner(db, 1, row.id, dict(KYC))
    assert partners.set_partner_status(db, 1, row.id, "approve").status == "approved"


def test_distribution_territory_then_round_robin(db):
    locality = make_partner(db, "9000000001",
                            territories=["indore:vijay nagar"])
    city = make_partner(db, "9000000002", territories=["indore"])
    outsider = make_partner(db, "9000000003", territories=["bhopal"])
    lead = {"lead_ref": "L1", "city": "Indore", "locality": "Vijay Nagar"}
    first = partners.distribute_lead(db, 1, lead)
    assert first.partner_id == locality.id and first.rule == "territory"
    # Locality pool has one member: it keeps winning that territory.
    second = partners.distribute_lead(db, 1, dict(lead, lead_ref="L2"))
    assert second.partner_id == locality.id
    # City-only lead goes to the city partner (locality partner has no
    # bare-city territory), not the outsider.
    third = partners.distribute_lead(
        db, 1, {"lead_ref": "L3", "city": "Indore", "locality": "Palasia"})
    assert third.partner_id == city.id and third.rule == "territory"
    # No territory match: round-robin fallback picks fewest held leads.
    fourth = partners.distribute_lead(
        db, 1, {"lead_ref": "L4", "city": "Ujjain"})
    assert fourth.rule == "round_robin"
    assert fourth.partner_id == outsider.id  # 0 held vs city 1, locality 2
    audit = partners.list_assignments(db, 1)
    assert [a.lead_ref for a in audit] == ["L4", "L3", "L2", "L1"]
    assert partners.get_partner(db, 1, locality.id).assignments_count == 2


def test_distribution_modes_capacity_and_manual(db):
    capped = make_partner(db, "9000000001", territories=["indore"],
                          max_active_leads=1)
    other = make_partner(db, "9000000002", territories=["indore"])
    pending = make_partner(db, "9000000003", approve=False)
    partners.distribute_lead(db, 1, {"lead_ref": "L1", "city": "Indore"})
    # Capped partner full -> next territory lead goes to the other.
    row = partners.distribute_lead(db, 1, {"lead_ref": "L2", "city": "Indore"})
    assert row.partner_id == other.id
    with pytest.raises(ValidationError, match="territory"):
        partners.distribute_lead(db, 1, {"lead_ref": "L3", "city": "Ratlam",
                                         "mode": "territory_only"})
    with pytest.raises(ValidationError, match="not approved"):
        partners.distribute_lead(db, 1, {"lead_ref": "L4",
                                         "partner_id": pending.id})
    with pytest.raises(ValidationError, match="capacity"):
        partners.distribute_lead(db, 1, {"lead_ref": "L5",
                                         "partner_id": capped.id})
    manual = partners.distribute_lead(db, 1, {"lead_ref": "L6",
                                              "partner_id": other.id})
    assert manual.rule == "manual"
    with pytest.raises(ValidationError):
        partners.distribute_lead(db, 1, {"city": "Indore"})  # no lead ref/id
    with pytest.raises(ValidationError):
        partners.distribute_lead(db, 2, {"lead_ref": "LX", "city": "Indore"})


def test_round_robin_fairness_and_reassign(db):
    a = make_partner(db, "9000000001")
    b = make_partner(db, "9000000002")
    picks = [partners.distribute_lead(
        db, 1, {"lead_ref": "L%d" % i, "mode": "round_robin"}).partner_id
        for i in range(4)]
    assert picks == [a.id, b.id, a.id, b.id]
    first = partners.list_assignments(db, 1)[-1]
    moved = partners.reassign_lead(db, 1, first.id, b.id, "a on leave")
    assert moved.rule == "reassign"
    assert moved.previous_partner_id == a.id
    assert partners.get_partner(db, 1, a.id).assignments_count == 1
    assert partners.get_partner(db, 1, b.id).assignments_count == 3
    with pytest.raises(ValidationError):
        partners.reassign_lead(db, 1, moved.id, b.id)  # already there
    with pytest.raises(NotFoundError):
        partners.reassign_lead(db, 2, moved.id, a.id)


def test_commission_math_lifecycle_and_summary(db):
    partner = make_partner(db, "9000000001")  # 200 bps default
    row = partners.create_commission(db, 1, {
        "partner_id": partner.id, "deal_ref": "A-501",
        "sale_value": 10_000_000, "tds_bps": 200, "due_date": "2027-01-15"})
    assert row.amount == 200_000           # 2% of 1 Cr
    assert row.net_amount == 196_000       # minus 2% TDS
    assert row.status == "accrued"
    with pytest.raises(ValidationError):
        partners.set_commission_status(db, 1, row.id, "paid")  # must invoice/due first
    partners.set_commission_status(db, 1, row.id, "invoiced",
                                   {"invoiced_date": "2027-01-02"})
    partners.set_commission_status(db, 1, row.id, "due")
    assert partners.commission_dict(row, date(2027, 1, 16))["is_overdue"] is True
    assert partners.commission_dict(row, date(2027, 1, 15))["is_overdue"] is False
    overdue, total = partners.list_commissions(
        db, 1, overdue_only=True, today=date(2027, 1, 16))
    assert total == 1 and overdue[0].id == row.id
    partners.set_commission_status(db, 1, row.id, "paid",
                                   {"paid_date": "2027-01-20"})
    with pytest.raises(ValidationError):
        partners.set_commission_status(db, 1, row.id, "cancelled")
    summary = partners.commission_summary(db, 1, partner.id)
    assert summary["paid_net_amount"] == 196_000
    assert summary["outstanding_net_amount"] == 0
    with pytest.raises(NotFoundError):
        partners.create_commission(db, 2, {"partner_id": partner.id,
                                           "sale_value": 100})


def test_commission_reminders_generation_only(db):
    partner = make_partner(db, "9000000001")
    row = partners.create_commission(db, 1, {
        "partner_id": partner.id, "deal_ref": "A-502",
        "sale_value": 5_000_000, "due_date": "2027-02-10"})
    created = partners.generate_commission_reminders(
        db, 1, row.id, today=date(2027, 2, 1))
    assert sorted(r.remind_on for r in created) == [
        "2027-02-03", "2027-02-07", "2027-02-10", "2027-02-13"]
    # Idempotent regeneration.
    assert partners.generate_commission_reminders(
        db, 1, row.id, today=date(2027, 2, 1)) == []
    due = list_reminders(db, 1, kind="commission", due_by="2027-02-07")
    assert [r.remind_on for r in due] == ["2027-02-03", "2027-02-07"]
    assert list_reminders(db, 2, kind="commission") == []
    # Paying cancels pending reminders; regenerating stays empty.
    partners.set_commission_status(db, 1, row.id, "invoiced")
    partners.set_commission_status(db, 1, row.id, "paid")
    assert list_reminders(db, 1, kind="commission", status="pending") == []
    assert partners.generate_commission_reminders(db, 1, row.id) == []
    cancelled = list_reminders(db, 1, kind="commission", status="cancelled")
    assert len(cancelled) == 4
    # No due date -> no schedule.
    nodue = partners.create_commission(db, 1, {"partner_id": partner.id,
                                               "sale_value": 1000})
    with pytest.raises(ValidationError, match="due_date"):
        partners.generate_commission_reminders(db, 1, nodue.id)
