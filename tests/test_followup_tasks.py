"""Persistent follow-up tasks: idempotency, due/upcoming, lifecycle."""
import uuid
from datetime import datetime, timedelta, timezone

from app.db import SessionLocal
from app.leads import Lead


def register(client):
    email = "fu-%s@example.com" % uuid.uuid4().hex[:10]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": "FU Realty", "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return {"Authorization": "Bearer " + body["token"]}, body["tenant_id"]


def seed_lead(tenant_id):
    with SessionLocal() as db:
        lead = Lead(tenant_id=tenant_id, name="Riya", phone="9876543210",
                    source="portal")
        db.add(lead)
        db.commit()
        return lead.id


def when(hours):
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()


def create(client, headers, lead_id, **overrides):
    payload = {"lead_id": lead_id, "due_at": when(24),
               "title": "Price update bhejo", "channel": "whatsapp"}
    payload.update(overrides)
    return client.post("/api/followups", headers=headers, json=payload)


def test_create_and_idempotency_key(client):
    headers, tenant_id = register(client)
    lead_id = seed_lead(tenant_id)
    first = create(client, headers, lead_id, idempotency_key="k-1")
    assert first.status_code == 201, first.text
    assert first.json()["duplicate"] is False
    assert first.json()["status"] == "pending"
    retry = create(client, headers, lead_id, idempotency_key="k-1",
                   title="Alag title, same key")
    assert retry.status_code == 200, retry.text
    assert retry.json()["id"] == first.json()["id"]
    assert retry.json()["duplicate"] is True
    listed = client.get("/api/followups", headers=headers).json()
    assert listed["total"] == 1
    # No key supplied: server generates one and returns it.
    auto = create(client, headers, lead_id)
    assert auto.status_code == 201 and auto.json()["idempotency_key"]


def test_due_upcoming_views_and_mark_due(client):
    headers, tenant_id = register(client)
    lead_id = seed_lead(tenant_id)
    overdue = create(client, headers, lead_id, due_at=when(-2),
                     idempotency_key="due-1").json()
    future = create(client, headers, lead_id, due_at=when(48),
                    idempotency_key="up-1").json()
    due = client.get("/api/followups", headers=headers,
                     params={"view": "due"}).json()
    assert [t["id"] for t in due["followups"]] == [overdue["id"]]
    upcoming = client.get("/api/followups", headers=headers,
                          params={"view": "upcoming"}).json()
    assert [t["id"] for t in upcoming["followups"]] == [future["id"]]

    marked = client.post("/api/followups/mark-due", headers=headers)
    assert marked.status_code == 200, marked.text
    assert [t["id"] for t in marked.json()["marked_due"]] == [overdue["id"]]
    assert marked.json()["marked_due"][0]["status"] == "due"
    # Deterministic: a second sweep at the same moment flips nothing.
    again = client.post("/api/followups/mark-due", headers=headers).json()
    assert again["count"] == 0
    # Still listed as due (open + past due), future task untouched.
    due_after = client.get("/api/followups", headers=headers,
                           params={"view": "due"}).json()
    assert [t["id"] for t in due_after["followups"]] == [overdue["id"]]


def test_complete_cancel_reschedule_transitions(client):
    headers, tenant_id = register(client)
    lead_id = seed_lead(tenant_id)
    task = create(client, headers, lead_id, idempotency_key="t-1").json()
    moved = client.post("/api/followups/%d/reschedule" % task["id"],
                        headers=headers, json={"due_at": when(72)})
    assert moved.status_code == 200 and moved.json()["status"] == "pending"
    done = client.post("/api/followups/%d/complete" % task["id"], headers=headers)
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "completed" and done.json()["completed_at"]
    # Idempotent complete; cancel/reschedule of completed: 409.
    assert client.post("/api/followups/%d/complete" % task["id"],
                       headers=headers).status_code == 200
    assert client.post("/api/followups/%d/cancel" % task["id"],
                       headers=headers).status_code == 409
    assert client.post("/api/followups/%d/reschedule" % task["id"], headers=headers,
                       json={"due_at": when(96)}).status_code == 409

    other = create(client, headers, lead_id, idempotency_key="t-2").json()
    cancelled = client.post("/api/followups/%d/cancel" % other["id"],
                            headers=headers, json={"note": "Lead ne mana kiya"})
    assert cancelled.json()["status"] == "cancelled"
    assert client.post("/api/followups/%d/complete" % other["id"],
                       headers=headers).status_code == 409


def test_visit_link_must_match_lead_and_tenant(client):
    headers, tenant_id = register(client)
    lead_id = seed_lead(tenant_id)
    other_lead = seed_lead(tenant_id)
    prop = client.post("/api/properties", headers=headers, json={
        "title": "Flat", "locality": "Palasia", "price": 4_000_000,
        "bhk": 2}).json()
    visit = client.post("/api/visits", headers=headers, json={
        "lead_id": lead_id, "property_id": prop["id"],
        "slot_at": when(48)}).json()
    ok = create(client, headers, lead_id, visit_id=visit["id"],
                idempotency_key="v-1")
    assert ok.status_code == 201 and ok.json()["visit_id"] == visit["id"]
    mismatch = create(client, headers, other_lead, visit_id=visit["id"],
                      idempotency_key="v-2")
    assert mismatch.status_code == 422, mismatch.text
    missing = create(client, headers, lead_id, visit_id=999999999,
                     idempotency_key="v-3")
    assert missing.status_code == 404


def test_tenant_isolation_and_validation(client):
    headers_a, tenant_a = register(client)
    headers_b, tenant_b = register(client)
    lead_a = seed_lead(tenant_a)
    task = create(client, headers_a, lead_a, idempotency_key="iso-1").json()
    assert client.get("/api/followups", headers=headers_b).json()["total"] == 0
    assert client.get("/api/followups/%d" % task["id"],
                      headers=headers_b).status_code == 404
    assert client.post("/api/followups/%d/complete" % task["id"],
                       headers=headers_b).status_code == 404
    # Another tenant's lead cannot be tasked; bad channel/view: 422.
    assert create(client, headers_b, lead_a).status_code == 404
    assert create(client, headers_a, lead_a, channel="pigeon").status_code == 422
    assert client.get("/api/followups", headers=headers_a,
                      params={"view": "later"}).status_code == 422
    assert client.get("/api/followups").status_code == 401
    # Same idempotency key in another tenant is a different task.
    lead_b = seed_lead(tenant_b)
    other = create(client, headers_b, lead_b, idempotency_key="iso-1")
    assert other.status_code == 201 and other.json()["id"] != task["id"]
