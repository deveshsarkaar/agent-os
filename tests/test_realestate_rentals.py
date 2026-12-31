"""M4 rentals: verification checklist, rent schedule, maintenance SLA."""
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Tenant
from app.realestate import rentals
from app.realestate.common import (
    NotFoundError, ValidationError, ensure_schema, list_reminders,
)

ALL_VERIFIED = {item: "verified" for item in (
    "id_proof", "address_proof", "income_proof", "police_verification",
    "references", "photo")}


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    with Session(engine) as session:
        ensure_schema(session)
        session.add_all([Tenant(id=1, slug="a", name="A"),
                         Tenant(id=2, slug="b", name="B")])
        session.commit()
        yield session


def make_lease(db, tenant=1, verify=True, activate=True, **over):
    fields = {"property_ref": "2BHK, Vijay Nagar", "landlord_name": "Sharma",
              "tenant_name": "Priya", "tenant_phone": "9812345678",
              "monthly_rent": 20_000, "deposit": 40_000,
              "start_date": "2027-01-01", "end_date": "2027-12-31",
              "rent_due_day": 5, "escalation_bps": 500}
    fields.update(over)
    row = rentals.create_lease(db, tenant, fields)
    if verify:
        rentals.update_verification(db, tenant, row.id, dict(ALL_VERIFIED))
    if activate:
        rentals.set_lease_status(db, tenant, row.id, "active")
    return rentals.get_lease(db, tenant, row.id)


def test_verification_checklist_gates_activation(db):
    lease = make_lease(db, verify=False, activate=False)
    assert lease.verification_status == "not_started"
    with pytest.raises(ValidationError, match="verification"):
        rentals.set_lease_status(db, 1, lease.id, "active")
    rentals.update_verification(db, 1, lease.id, {"id_proof": "received"})
    assert rentals.get_lease(db, 1, lease.id).verification_status == "in_progress"
    rentals.update_verification(db, 1, lease.id,
                                {"police_verification": "rejected"})
    assert rentals.get_lease(db, 1, lease.id).verification_status == "rejected"
    items = dict(ALL_VERIFIED, photo="waived")
    lease = rentals.update_verification(db, 1, lease.id, items)
    assert lease.verification_status == "verified"
    assert rentals.set_lease_status(db, 1, lease.id, "active").status == "active"
    with pytest.raises(ValidationError):
        rentals.update_verification(db, 1, lease.id, {"passport": "verified"})
    with pytest.raises(ValidationError):
        rentals.update_verification(db, 1, lease.id, {"id_proof": "maybe"})
    with pytest.raises(NotFoundError):
        rentals.update_verification(db, 2, lease.id, dict(ALL_VERIFIED))


def test_lease_validation_and_lifecycle(db):
    with pytest.raises(ValidationError):
        make_lease(db, start_date="2027-12-31", end_date="2027-01-01")
    with pytest.raises(ValidationError):
        make_lease(db, monthly_rent=0)
    with pytest.raises(ValidationError):
        make_lease(db, rent_due_day=31)
    lease = make_lease(db)
    rentals.set_lease_status(db, 1, lease.id, "notice")
    rentals.set_lease_status(db, 1, lease.id, "ended")
    with pytest.raises(ValidationError):
        rentals.set_lease_status(db, 1, lease.id, "active")
    assert rentals.list_leases(db, 2)[1] == 0


def test_rent_schedule_escalation_proration_idempotent(db):
    # 11.5 months from mid-Jan 2027 to end-Dec 2028: first month
    # prorated, second year escalated 5%.
    lease = make_lease(db, start_date="2027-01-16", end_date="2028-01-15")
    created = rentals.generate_rent_schedule(db, 1, lease.id)
    assert len(created) == 13
    by_period = {r.period: r for r in created}
    # Jan 2027: 16 of 31 days of Rs 20,000 -> 10,323 (rounded).
    assert by_period["2027-01"].amount == 10323
    assert by_period["2027-01"].due_date == "2027-01-16"  # not before start
    assert by_period["2027-02"].amount == 20_000
    assert by_period["2027-02"].due_date == "2027-02-05"
    assert by_period["2027-12"].amount == 20_000
    # Jan 2028 is year 2 (escalated to 21,000), 15 of 31 days -> 10,161.
    assert by_period["2028-01"].amount == 10161
    # Regeneration never duplicates or rewrites.
    assert rentals.generate_rent_schedule(db, 1, lease.id) == []
    assert len(rentals.list_rent_invoices(db, 1, lease.id)) == 13
    with pytest.raises(NotFoundError):
        rentals.generate_rent_schedule(db, 2, lease.id)


def test_rent_refresh_pay_partial_overpay_and_summary(db):
    lease = make_lease(db, end_date="2027-03-31", escalation_bps=0)
    rentals.generate_rent_schedule(db, 1, lease.id)
    invoices = rentals.list_rent_invoices(db, 1, lease.id)
    assert [r.period for r in invoices] == ["2027-01", "2027-02", "2027-03"]
    rentals.refresh_rent_statuses(db, 1, lease.id, date(2027, 2, 1))
    statuses = {r.period: r.status
                for r in rentals.list_rent_invoices(db, 1, lease.id)}
    assert statuses == {"2027-01": "overdue", "2027-02": "due",
                        "2027-03": "scheduled"}
    jan = invoices[0]
    rentals.pay_rent(db, 1, jan.id, {"amount": 12_000,
                                     "paid_date": "2027-02-02"})
    jan = rentals.list_rent_invoices(db, 1, lease.id)[0]
    assert jan.status == "partial"
    assert rentals.rent_dict(jan, date(2027, 2, 2))["is_overdue"] is True
    assert rentals.rent_dict(jan, date(2027, 2, 2))["balance"] == 8_000
    with pytest.raises(ValidationError, match="exceeds"):
        rentals.pay_rent(db, 1, jan.id, {"amount": 8_001})
    rentals.pay_rent(db, 1, jan.id, {"amount": 8_000})
    jan = rentals.list_rent_invoices(db, 1, lease.id)[0]
    assert jan.status == "paid"
    with pytest.raises(ValidationError):
        rentals.pay_rent(db, 1, jan.id, {"amount": 1})
    summary = rentals.rent_summary(db, 1, lease.id, date(2027, 2, 2))
    assert summary["collected"] == 20_000
    assert summary["outstanding"] == 40_000
    assert summary["overdue_count"] == 0  # Feb due 5th, not yet overdue
    feb = rentals.list_rent_invoices(db, 1, lease.id)[1]
    rentals.waive_rent(db, 1, feb.id)
    assert rentals.rent_summary(db, 1, lease.id)["outstanding"] == 20_000


def test_rent_reminders_generation_and_cancel_on_pay(db):
    lease = make_lease(db, end_date="2027-02-28", escalation_bps=0)
    rentals.generate_rent_schedule(db, 1, lease.id)
    feb = rentals.list_rent_invoices(db, 1, lease.id)[1]
    created = rentals.generate_rent_reminders(
        db, 1, feb.id, today=date(2027, 1, 30))
    assert sorted(r.remind_on for r in created) == [
        "2027-01-31", "2027-02-04", "2027-02-05", "2027-02-08"]
    assert rentals.generate_rent_reminders(db, 1, feb.id,
                                           today=date(2027, 1, 30)) == []
    due = list_reminders(db, 1, kind="rent", due_by="2027-02-04")
    assert [r.remind_on for r in due] == ["2027-01-31", "2027-02-04"]
    rentals.pay_rent(db, 1, feb.id, {"amount": 20_000})
    assert list_reminders(db, 1, kind="rent", status="pending") == []
    assert rentals.generate_rent_reminders(db, 1, feb.id) == []


def test_maintenance_sla_lifecycle_and_breach(db):
    lease = make_lease(db)
    reported = datetime(2027, 3, 1, 9, 0, tzinfo=timezone.utc)
    ticket = rentals.create_ticket(db, 1, {
        "lease_id": lease.id, "title": "Kitchen tap leaking",
        "category": "plumbing", "priority": "urgent",
        "reported_by": "Priya", "reported_at": reported.isoformat()})
    assert ticket.sla_hours == 4
    assert rentals.ticket_dict(ticket, reported)["sla_due_at"] == \
        "2027-03-01T13:00:00+00:00"
    assert ticket.property_ref == lease.property_ref
    later = datetime(2027, 3, 1, 14, 0, tzinfo=timezone.utc)
    assert rentals.ticket_dict(ticket, later)["sla_breached"] is True
    rows, total = rentals.list_tickets(db, 1, breached_only=True, now=later)
    assert total == 1 and rows[0].id == ticket.id
    assert rentals.list_tickets(db, 2, breached_only=True, now=later)[1] == 0

    ticket = rentals.update_ticket(db, 1, ticket.id,
                                   {"assignee": "Plumber Ram"})
    assert ticket.status == "assigned"  # assigning an open ticket moves it
    ticket = rentals.update_ticket(db, 1, ticket.id, {
        "status": "resolved", "now": later.isoformat(),
        "resolution_note": "Washer replaced", "cost_amount": 450})
    assert ticket.resolved_at is not None
    assert rentals.ticket_dict(ticket, later)["resolved_late"] is True
    assert rentals.ticket_dict(ticket, later)["sla_breached"] is False
    rentals.update_ticket(db, 1, ticket.id, {"status": "closed"})
    with pytest.raises(ValidationError):
        rentals.update_ticket(db, 1, ticket.id, {"status": "in_progress"})
    reopened = rentals.update_ticket(db, 1, ticket.id, {
        "status": "open", "now": "2027-03-02T09:00:00+00:00"})
    assert reopened.resolved_at is None
    assert rentals.ticket_dict(reopened)["sla_due_at"] == \
        "2027-03-02T13:00:00+00:00"
    with pytest.raises(ValidationError):
        rentals.create_ticket(db, 1, {"title": "x", "category": "magic"})
    with pytest.raises(NotFoundError):
        rentals.create_ticket(db, 2, {"title": "x", "lease_id": lease.id})
