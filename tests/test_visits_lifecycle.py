"""Site-visit lifecycle: reschedule/cancel/outcome, conflicts, isolation."""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.db import SessionLocal
from app.leads import Lead
from app.models import AuditEvent, EventOutbox


def register(client):
    email = "life-%s@example.com" % uuid.uuid4().hex[:10]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": "Life Realty", "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return {"Authorization": "Bearer " + body["token"]}, body["tenant_id"]


def seed_lead(client, headers, tenant_id):
    with SessionLocal() as db:
        lead = Lead(tenant_id=tenant_id, name="Riya", phone="9876543210",
                    source="portal")
        db.add(lead)
        db.commit()
        return lead.id


def seed_property(client, headers, **overrides):
    payload = {"title": "Skyline 2BHK", "locality": "Vijay Nagar",
               "city": "Indore", "price": 5_000_000, "bhk": 2}
    payload.update(overrides)
    resp = client.post("/api/properties", headers=headers, json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def slot(days=2, hour=11):
    base = datetime.now(timezone.utc) + timedelta(days=days)
    return base.replace(hour=hour, minute=0, second=0, microsecond=0)


def book(client, headers, lead_id, property_id, when):
    return client.post("/api/visits", headers=headers, json={
        "lead_id": lead_id, "property_id": property_id,
        "slot_at": when.isoformat()})


def setup_tenant(client):
    headers, tenant_id = register(client)
    return headers, tenant_id, seed_lead(client, headers, tenant_id), \
        seed_property(client, headers)


def test_reschedule_moves_slot_and_frees_old(client):
    headers, _, lead_id, property_id = setup_tenant(client)
    visit = book(client, headers, lead_id, property_id, slot(2, 11)).json()
    assert visit["status"] == "scheduled"
    moved = client.post("/api/visits/%d/reschedule" % visit["id"],
                        headers=headers, json={"slot_at": slot(3, 12).isoformat()})
    assert moved.status_code == 200, moved.text
    assert datetime.fromisoformat(moved.json()["slot_at"]) == slot(3, 12)
    # Old slot is free for a fresh booking; new slot now conflicts.
    assert book(client, headers, lead_id, property_id, slot(2, 11)).status_code == 201
    assert book(client, headers, lead_id, property_id, slot(3, 12)).status_code == 409
    # Reschedule into the past is 422; onto an occupied slot is 409.
    past = datetime.now(timezone.utc) - timedelta(days=1)
    assert client.post("/api/visits/%d/reschedule" % visit["id"], headers=headers,
                       json={"slot_at": past.isoformat()}).status_code == 422
    assert client.post("/api/visits/%d/reschedule" % visit["id"], headers=headers,
                       json={"slot_at": slot(2, 11).isoformat()}).status_code == 409


def test_cancel_then_rebook_same_slot(client):
    headers, _, lead_id, property_id = setup_tenant(client)
    visit = book(client, headers, lead_id, property_id, slot(2, 10)).json()
    cancelled = client.post("/api/visits/%d/cancel" % visit["id"], headers=headers)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    # Idempotent cancel; rebooking the same slot reactivates the row.
    again = client.post("/api/visits/%d/cancel" % visit["id"], headers=headers)
    assert again.status_code == 200 and again.json()["status"] == "cancelled"
    rebooked = book(client, headers, lead_id, property_id, slot(2, 10))
    assert rebooked.status_code == 201, rebooked.text
    assert rebooked.json()["id"] == visit["id"]
    assert rebooked.json()["status"] == "scheduled"


def test_outcome_transitions_and_terminal_guards(client):
    headers, _, lead_id, property_id = setup_tenant(client)
    visit = book(client, headers, lead_id, property_id, slot(2, 9)).json()
    done = client.patch("/api/visits/%d/outcome" % visit["id"], headers=headers,
                        json={"outcome": "completed", "note": "Pasand aaya"})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "completed"
    assert done.json()["outcome_note"] == "Pasand aaya"
    # Same outcome again: idempotent. Different terminal state: 409.
    assert client.patch("/api/visits/%d/outcome" % visit["id"], headers=headers,
                        json={"outcome": "completed"}).status_code == 200
    assert client.patch("/api/visits/%d/outcome" % visit["id"], headers=headers,
                        json={"outcome": "no_show"}).status_code == 409
    assert client.post("/api/visits/%d/cancel" % visit["id"],
                       headers=headers).status_code == 409
    assert client.post("/api/visits/%d/reschedule" % visit["id"], headers=headers,
                       json={"slot_at": slot(4).isoformat()}).status_code == 409
    # Bad outcome value: 422.
    other = book(client, headers, lead_id, property_id, slot(2, 13)).json()
    assert client.patch("/api/visits/%d/outcome" % other["id"], headers=headers,
                        json={"outcome": "maybe"}).status_code == 422
    no_show = client.patch("/api/visits/%d/outcome" % other["id"], headers=headers,
                           json={"outcome": "no_show"})
    assert no_show.json()["status"] == "no_show"


def test_archived_property_cannot_be_booked(client):
    headers, _, lead_id, property_id = setup_tenant(client)
    client.post("/api/properties/%d/archive" % property_id, headers=headers)
    resp = book(client, headers, lead_id, property_id, slot(2, 11))
    assert resp.status_code == 409, resp.text


def test_list_filters_pagination_and_day_compat(client):
    headers, _, lead_id, property_id = setup_tenant(client)
    ids = []
    for hour in (9, 11, 13):
        ids.append(book(client, headers, lead_id, property_id,
                        slot(6, hour)).json()["id"])
    client.post("/api/visits/%d/cancel" % ids[2], headers=headers)
    day = slot(6).date().isoformat()
    by_day = client.get("/api/visits", headers=headers, params={"day": day})
    assert [v["id"] for v in by_day.json()["visits"]] == ids  # original contract
    scheduled = client.get("/api/visits", headers=headers, params={
        "day": day, "status": "scheduled"}).json()
    assert [v["id"] for v in scheduled["visits"]] == ids[:2]
    by_lead = client.get("/api/visits", headers=headers,
                         params={"lead_id": lead_id, "limit": 2}).json()
    assert by_lead["total"] == 3 and len(by_lead["visits"]) == 2
    assert client.get("/api/visits", headers=headers,
                      params={"limit": 500}).status_code == 422
    assert client.get("/api/visits", headers=headers,
                      params={"status": "nope"}).status_code == 422


def test_cross_tenant_visit_404(client):
    headers_a, _, lead_a, property_a = setup_tenant(client)
    headers_b, _, _, _ = setup_tenant(client)
    visit = book(client, headers_a, lead_a, property_a, slot(2, 11)).json()
    assert client.get("/api/visits/%d" % visit["id"],
                      headers=headers_b).status_code == 404
    assert client.post("/api/visits/%d/cancel" % visit["id"],
                       headers=headers_b).status_code == 404
    assert client.post("/api/visits/%d/reschedule" % visit["id"], headers=headers_b,
                       json={"slot_at": slot(3).isoformat()}).status_code == 404
    assert client.patch("/api/visits/%d/outcome" % visit["id"], headers=headers_b,
                        json={"outcome": "completed"}).status_code == 404
    # Still scheduled for the owner.
    got = client.get("/api/visits/%d" % visit["id"], headers=headers_a)
    assert got.json()["status"] == "scheduled"


def test_audit_and_outbox_emitted(client):
    headers, tenant_id, lead_id, property_id = setup_tenant(client)
    visit = book(client, headers, lead_id, property_id, slot(2, 11)).json()
    client.post("/api/visits/%d/cancel" % visit["id"], headers=headers)
    with SessionLocal() as db:
        actions = [row.action for row in db.scalars(select(AuditEvent).where(
            AuditEvent.tenant_id == tenant_id)).all()]
        kinds = [row.kind for row in db.scalars(select(EventOutbox).where(
            EventOutbox.tenant_id == tenant_id)).all()]
    assert "visit.booked" in actions and "visit.cancelled" in actions
    assert "visit.booked" in kinds and "visit.cancelled" in kinds


def test_old_schema_site_visits_upgraded_in_place():
    """A pre-existing site_visits table gains status; rows survive."""
    from sqlalchemy import create_engine, inspect, text

    from app.visits.service import ensure_tables

    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE tenants (id INTEGER PRIMARY KEY, slug VARCHAR(64),"
            " name VARCHAR(200), created_at DATETIME)"))
        conn.execute(text(
            "CREATE TABLE leads (id INTEGER PRIMARY KEY, tenant_id INTEGER,"
            " name VARCHAR(200), phone VARCHAR(20), source VARCHAR(120),"
            " message TEXT, budget INTEGER, created_at DATETIME)"))
        conn.execute(text(
            "CREATE TABLE properties (id INTEGER PRIMARY KEY,"
            " tenant_id INTEGER, title VARCHAR(200), area VARCHAR(120),"
            " price INTEGER, bhk INTEGER, created_at DATETIME)"))
        conn.execute(text(
            "CREATE TABLE site_visits (id INTEGER PRIMARY KEY,"
            " tenant_id INTEGER, lead_id INTEGER, property_id INTEGER,"
            " slot_at DATETIME, created_at DATETIME,"
            " UNIQUE (tenant_id, lead_id, property_id, slot_at))"))
        conn.execute(text("INSERT INTO tenants VALUES (1, 'a', 'A', NULL)"))
        conn.execute(text(
            "INSERT INTO site_visits VALUES (1, 1, 1, 1,"
            " '2026-12-25 11:00:00', '2026-12-20 00:00:00')"))
    ensure_tables(engine)
    ensure_tables(engine)  # idempotent second run
    columns = {c["name"] for c in inspect(engine).get_columns("site_visits")}
    assert {"status", "outcome_note", "updated_at"} <= columns
    from sqlalchemy.orm import Session
    with Session(engine) as db:
        row = db.execute(text(
            "SELECT status, outcome_note FROM site_visits WHERE id = 1")).one()
    assert row == ("scheduled", "")
