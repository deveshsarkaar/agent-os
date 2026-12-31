"""M4 NRI desk (timezone windows/queue) + portal intake hardening."""
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.leads import Lead
from app.models import Tenant
from app.realestate import nri, portal_intake
from app.realestate.common import (
    NotFoundError, ValidationError, ensure_schema,
)
from app.realestate.portal_intake import IntakeError

TOKENS = {"NINETY_NINE_ACRES_WEBHOOK_TOKEN": "fake-99",
          "MAGICBRICKS_WEBHOOK_TOKEN": "fake-mb",
          "HOUSING_COM_WEBHOOK_TOKEN": "fake-housing"}


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    with Session(engine) as session:
        ensure_schema(session)
        session.add_all([Tenant(id=1, slug="a", name="A"),
                         Tenant(id=2, slug="b", name="B")])
        session.commit()
        yield session


@pytest.fixture(autouse=True)
def portal_tokens(monkeypatch):
    for name, value in TOKENS.items():
        monkeypatch.setenv(name, value)


# ---------------------------------------------------------------------- NRI
def test_reply_window_inside_and_outside():
    now = "2027-01-15T20:00:00+00:00"
    # New York 15:00 EST: inside 09-21, reply now.
    window = nri.reply_window({"timezone": "America/New_York", "now": now})
    assert window["in_reply_window_now"] is True
    assert window["scheduled_for_utc"] == "2027-01-15T20:00:00+00:00"
    # Dubai 00:00 local: wait for 09:00 Dubai = 05:00 UTC next day.
    window = nri.reply_window({"timezone": "Asia/Dubai", "now": now})
    assert window["in_reply_window_now"] is False
    assert window["scheduled_for_utc"] == "2027-01-16T05:00:00+00:00"
    assert window["scheduled_for_local"].startswith("2027-01-16T09:00")
    assert window["scheduled_for_ist"].startswith("2027-01-16T10:30")
    # Sydney 07:00 AEDT next day: quiet till 08:00, window opens 09:00
    # local = 22:00 UTC the same UTC day.
    window = nri.reply_window({"timezone": "Australia/Sydney", "now": now})
    assert window["scheduled_for_utc"] == "2027-01-15T22:00:00+00:00"
    # London 21:30: window closed + quiet hours -> tomorrow 09:00.
    window = nri.reply_window({"timezone": "Europe/London",
                               "now": "2027-01-15T21:30:00+00:00"})
    assert window["scheduled_for_utc"] == "2027-01-16T09:00:00+00:00"


def test_reply_window_quiet_hours_shrink_window():
    # Siesta quiet hours 13:00-15:00 inside a 09-21 window (UTC contact).
    window = nri.reply_window({
        "timezone": "UTC", "now": "2027-01-15T14:00:00+00:00",
        "quiet_start_hour": 13, "quiet_end_hour": 15})
    assert window["scheduled_for_utc"] == "2027-01-15T15:00:00+00:00"
    # Quiet hours disabled (start == end): 07:30 waits only for window.
    window = nri.reply_window({
        "timezone": "UTC", "now": "2027-01-15T07:30:00+00:00",
        "quiet_start_hour": 0, "quiet_end_hour": 0})
    assert window["scheduled_for_utc"] == "2027-01-15T09:00:00+00:00"
    # Quiet covering the whole window is a configuration error.
    with pytest.raises(ValidationError, match="quiet"):
        nri.reply_window({"timezone": "UTC",
                          "now": "2027-01-15T10:00:00+00:00",
                          "window_start_hour": 9, "window_end_hour": 17,
                          "quiet_start_hour": 8, "quiet_end_hour": 18})
    with pytest.raises(ValidationError, match="timezone"):
        nri.reply_window({"timezone": "Mars/Olympus"})
    with pytest.raises(ValidationError):
        nri.reply_window({"timezone": "UTC", "window_start_hour": 21,
                          "window_end_hour": 9})


def test_reply_window_dst_spring_forward():
    # 2027-03-14: US clocks jump 02:00 -> 03:00.  05:30 UTC is 00:30
    # EST; 09:00 local that day is EDT (UTC-4) = 13:00 UTC, not 14:00.
    scheduled = nri.next_reply_time(
        datetime(2027, 3, 14, 5, 30, tzinfo=timezone.utc),
        "America/New_York")
    assert scheduled == datetime(2027, 3, 14, 13, 0, tzinfo=timezone.utc)


def test_nri_queue_idempotent_due_and_cancel(db):
    fields = {"lead_ref": "NRI-1", "name": "Arjun", "phone": "+1 415 555 0132",
              "timezone": "Asia/Dubai", "message": "Brochure bhej dijiye",
              "now": "2027-01-15T20:00:00+00:00",
              "idempotency_key": "nri-1-welcome"}
    row = nri.queue_reply(db, 1, fields)
    assert row.status == "queued"
    assert nri.reply_dict(row)["scheduled_for"] == "2027-01-16T05:00:00+00:00"
    again = nri.queue_reply(db, 1, fields)
    assert again.id == row.id  # idempotent re-queue
    assert nri.list_replies(db, 1, due_by="2027-01-16T04:00:00+00:00") == []
    due = nri.list_replies(db, 1, due_by="2027-01-16T05:00:00+00:00")
    assert [r.id for r in due] == [row.id]
    assert nri.list_replies(db, 2) == []
    assert nri.mark_due_replies_ready(
        db, 1, datetime(2027, 1, 16, 6, 0, tzinfo=timezone.utc)) == 1
    assert nri.list_replies(db, 1, status="ready")[0].id == row.id
    with pytest.raises(ValidationError):
        nri.set_reply_status(db, 1, row.id, "sent")  # no sending here
    other = nri.queue_reply(db, 1, dict(fields, idempotency_key="nri-2"))
    nri.set_reply_status(db, 1, other.id, "cancelled")
    with pytest.raises(ValidationError):
        nri.set_reply_status(db, 1, other.id, "ready")
    with pytest.raises(NotFoundError):
        nri.set_reply_status(db, 2, row.id, "cancelled")


# ------------------------------------------------------------------- portal
def webhook_99(db, tenant=1, **over):
    payload = {"lead_id": "99A-1", "name": "Rohit Sharma",
               "mobile": "09876543210", "email": "rohit@example.com",
               "project": "Godrej Woods", "city": "Noida",
               "locality": "Sector 43", "budget": "85 Lacs - 1.1 Cr",
               "notes": "Weekend visit", "lead_date": "2027-01-10T10:00:00Z"}
    payload.update(over)
    return portal_intake.ingest_webhook(
        db, tenant, "99acres", {"token": "fake-99", "payload": payload})


def test_webhook_intake_persists_and_links_lead(db):
    row, duplicate = webhook_99(db)
    assert duplicate is False
    assert row.source == "99acres" and row.channel == "webhook"
    assert row.phone == "+919876543210"
    assert (row.budget_min, row.budget_max) == (8_500_000, 11_000_000)
    lead = db.scalar(select(Lead).where(Lead.id == row.lead_id))
    assert lead.tenant_id == 1 and lead.source == "99acres"
    assert lead.phone == "919876543210" and lead.budget == 11_000_000
    events = portal_intake.list_intake_events(db, 1, row.id)
    assert [e.action for e in events] == ["created"]


def test_webhook_redelivery_merges_by_external_id(db):
    row, _ = webhook_99(db)
    again, duplicate = webhook_99(db, mobile="9000000009",
                                  notes="Also wants floor plan")
    assert duplicate is True and again.id == row.id
    assert again.times_seen == 2
    assert again.phone == "+919876543210"  # first phone kept
    assert "floor plan" in again.message
    assert again.received_at == "2027-01-10T10:00:00Z"  # earliest kept
    rows, total = portal_intake.list_portal_leads(db, 1)
    assert total == 1
    events = portal_intake.list_intake_events(db, 1, row.id)
    assert [e.action for e in events] == ["created", "merged"]
    assert events[1].dedupe_basis == "external_id"


def test_cross_portal_merge_and_different_property_is_new(db):
    row, _ = webhook_99(db)
    # Same buyer, same project, via MagicBricks email: merge + widen.
    merged, duplicate = portal_intake.ingest_email(db, 1, "magicbricks", {
        "subject": "New lead", "sender": "leads@magicbricks.com",
        "body": "Name: Rohit S\nMobile: +91 98765 43210\n"
                "Project: Godrej Woods\nCity: Noida\n"
                "Budget: 90 Lacs - 1.3 Cr\nMessage: Call after 6pm\n"})
    assert duplicate is True and merged.id == row.id
    assert merged.times_seen == 2
    assert (merged.budget_min, merged.budget_max) == (8_500_000, 13_000_000)
    assert "[MagicBricks] Call after 6pm" in merged.message
    lead = db.scalar(select(Lead).where(Lead.id == merged.lead_id))
    assert lead.budget == 13_000_000
    # Same buyer, different project: a genuinely new enquiry.
    other, duplicate = webhook_99(db, lead_id="99A-2",
                                  project="Godrej Golf Links")
    assert duplicate is False and other.id != row.id
    assert portal_intake.list_portal_leads(db, 1)[1] == 2


def test_email_parsing_labels_fallbacks_and_auto_detect(db):
    parsed = portal_intake.parse_portal_email(
        "auto", "Housing.com: new enquiry", 
        "Lead ID: H-77\nBuyer Name: Meera\nEmail: meera@example.com\n"
        "Interested In: Palm Grove\nLocality: Powai\nCity: Mumbai\n"
        "Budget: 2.5 Cr\n", "noreply@housing.com")
    assert parsed["source"] == "Housing.com"
    assert parsed["external_lead_id"] == "H-77"
    assert parsed["name"] == "Meera"
    assert parsed["budget_max"] == 25_000_000
    assert parsed["dedupe_basis"] == "email"
    # Unlabelled body: phone/email fallbacks, sender address ignored.
    parsed = portal_intake.parse_portal_email(
        "magicbricks", "Lead", "Call me on 9812345678 or write to "
        "buyer@example.com (via leads@magicbricks.com)",
        "leads@magicbricks.com")
    assert parsed["phone"] == "+919812345678"
    assert parsed["email"] == "buyer@example.com"
    with pytest.raises(IntakeError):
        portal_intake.parse_portal_email("auto", "Hello", "no contact here",
                                         "someone@example.org")
    with pytest.raises(IntakeError):
        portal_intake.parse_portal_email("housing_com", "x",
                                         "Name: Nobody\n", "")


def test_conflict_merge_phone_and_email_point_elsewhere(db):
    first, _ = webhook_99(db)  # phone P, email E, Godrej Woods
    # Second enquiry: same email, different phone, same project would
    # merge by email -- so use a different project to create it, then
    # re-point its property via a third delivery carrying P + E2...
    second, duplicate = portal_intake.ingest_email(db, 1, "housing_com", {
        "subject": "lead", "sender": "noreply@housing.com",
        "body": "Name: Rohit\nMobile: 9000000007\n"
                "Email: rohit.work@example.com\nProject: Godrej Woods\n"})
    assert duplicate is False  # different phone AND email: new enquiry
    # Third delivery bridges them: first's phone + second's email.
    bridged, duplicate = portal_intake.ingest_email(db, 1, "magicbricks", {
        "subject": "lead", "sender": "leads@magicbricks.com",
        "body": "Mobile: 9876543210\nEmail: rohit.work@example.com\n"
                "Project: Godrej Woods\nBudget: 1.2 Cr\n"})
    assert duplicate is True and bridged.id == first.id
    rows, total = portal_intake.list_portal_leads(db, 1)  # active only
    assert total == 1 and rows[0].id == first.id
    merged_rows, merged_total = portal_intake.list_portal_leads(
        db, 1, status="merged")
    assert merged_total == 1
    assert merged_rows[0].id == second.id
    assert merged_rows[0].merged_into_id == first.id
    assert bridged.budget_max == 12_000_000
    events = portal_intake.list_intake_events(db, 1, first.id)
    assert events[-1].action == "conflict_merged"


def test_portal_intake_errors_and_isolation(db, monkeypatch):
    with pytest.raises(IntakeError, match="invalid webhook token"):
        portal_intake.ingest_webhook(db, 1, "99acres", {
            "token": "wrong", "payload": {"mobile": "9876543210"}})
    monkeypatch.delenv("HOUSING_COM_WEBHOOK_TOKEN")
    with pytest.raises(IntakeError) as failure:
        portal_intake.ingest_webhook(db, 1, "housing_com", {
            "token": "x", "payload": {"mobile": "9876543210"}})
    assert failure.value.status_code == 503
    with pytest.raises(IntakeError, match="unknown portal"):
        portal_intake.ingest_webhook(db, 1, "olx", {"token": "x"})
    row, _ = webhook_99(db, tenant=1)
    # Same delivery under another tenant is that tenant's own lead.
    other, duplicate = webhook_99(db, tenant=2)
    assert duplicate is False and other.id != row.id
    assert portal_intake.list_portal_leads(db, 2)[1] == 1
    with pytest.raises(NotFoundError):
        portal_intake.get_portal_lead(db, 2, row.id)


def test_realestate_api_smoke_partner_lease_nri_portal(client):
    import uuid
    email = "re2-%s@example.com" % uuid.uuid4().hex[:10]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": "RE2 " + email, "industry": "real-estate"})
    headers = {"Authorization": "Bearer " + resp.json()["token"]}

    partner = client.post("/api/realestate/partners", headers=headers, json={
        "name": "CP One", "phone": "9811111111", "territories": ["indore"],
        "pan_last4": "234F", "id_proof_type": "aadhaar",
        "id_proof_last4": "9012", "bank_account_last4": "3456",
        "ifsc": "HDFC0001234", "agreement_signed": True})
    assert partner.status_code == 201, partner.text
    partner_id = partner.json()["id"]
    assert client.post("/api/realestate/partners/%d/approve" % partner_id,
                       headers=headers, json={}).json()["status"] == "approved"
    assigned = client.post("/api/realestate/lead-distribution",
                           headers=headers,
                           json={"lead_ref": "L1", "city": "Indore"})
    assert assigned.status_code == 201
    assert assigned.json()["partner_id"] == partner_id

    lease = client.post("/api/realestate/leases", headers=headers, json={
        "property_ref": "2BHK Palasia", "tenant_name": "Priya",
        "monthly_rent": 18000, "start_date": "2027-01-01",
        "end_date": "2027-06-30"})
    assert lease.status_code == 201, lease.text
    lease_id = lease.json()["id"]
    blocked = client.post("/api/realestate/leases/%d/status" % lease_id,
                          headers=headers, json={"status": "active"})
    assert blocked.status_code == 422  # verification gate
    client.post("/api/realestate/leases/%d/verification" % lease_id,
                headers=headers, json={"items": dict(ALL_VERIFIED_API)})
    assert client.post("/api/realestate/leases/%d/status" % lease_id,
                       headers=headers,
                       json={"status": "active"}).status_code == 200
    schedule = client.post(
        "/api/realestate/leases/%d/rent-schedule" % lease_id, headers=headers)
    assert schedule.json()["created"] == 6

    window = client.post("/api/realestate/nri/reply-window", headers=headers,
                         json={"timezone": "Asia/Dubai",
                               "now": "2027-01-15T20:00:00+00:00"})
    assert window.json()["scheduled_for_utc"] == "2027-01-16T05:00:00+00:00"

    intake = client.post("/api/realestate/portal-leads/99acres/webhook",
                         headers=headers, json={
                             "token": "fake-99",
                             "payload": {"lead_id": "API-1",
                                         "mobile": "9812222222",
                                         "project": "Skyline Heights"}})
    assert intake.status_code == 201, intake.text
    assert intake.json()["duplicate"] is False
    assert client.get("/api/realestate/portal-leads",
                      headers=headers).json()["total"] >= 1
    assert client.get("/api/realestate/partners").status_code == 401


ALL_VERIFIED_API = {item: "verified" for item in (
    "id_proof", "address_proof", "income_proof", "police_verification",
    "references", "photo")}
