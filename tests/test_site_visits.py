import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.db import Base, SessionLocal, engine
from app.leads import Lead
from app.visits import Property, SiteVisit


def register(client):
    email = "visits-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": "Visits Realty", "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    headers = {
        "Authorization": "Bearer " + body["token"],
        "x-tenant-id": str(body["tenant_id"]),
    }
    return headers, body["tenant_id"]


def seed_lead_property(tenant_id):
    Base.metadata.create_all(
        bind=engine, tables=[Lead.__table__, Property.__table__, SiteVisit.__table__])
    with SessionLocal() as db:
        lead = Lead(tenant_id=tenant_id, name="Riya", phone="9876543210",
                    source="portal", message="2BHK chahiye")
        prop = Property(tenant_id=tenant_id, title="Skyline 2BHK",
                        area="Vijay Nagar", price=5000000, bhk=2)
        db.add_all([lead, prop])
        db.commit()
        return lead.id, prop.id


@pytest.fixture(scope="module")
def two_tenants(client):
    headers_a, tenant_a = register(client)
    headers_b, tenant_b = register(client)
    lead_a, property_a = seed_lead_property(tenant_a)
    lead_b, property_b = seed_lead_property(tenant_b)
    return {
        "headers_a": headers_a, "tenant_a": tenant_a,
        "lead_a": lead_a, "property_a": property_a,
        "headers_b": headers_b, "tenant_b": tenant_b,
        "lead_b": lead_b, "property_b": property_b,
    }


def future_slot(days=2, hour=11):
    slot = datetime.now(timezone.utc) + timedelta(days=days)
    return slot.replace(hour=hour, minute=0, second=0, microsecond=0)


def book(client, headers, lead_id, property_id, slot):
    return client.post("/api/visits", headers=headers, json={
        "lead_id": lead_id, "property_id": property_id,
        "slot_at": slot.isoformat()})


def test_booking_created(client, two_tenants):
    t = two_tenants
    slot = future_slot(days=2, hour=11)
    resp = book(client, t["headers_a"], t["lead_a"], t["property_a"], slot)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["id"]
    assert body["tenant_id"] == t["tenant_a"]
    assert body["lead_id"] == t["lead_a"]
    assert body["property_id"] == t["property_a"]
    assert datetime.fromisoformat(body["slot_at"]) == slot


def test_same_lead_property_slot_again_409(client, two_tenants):
    t = two_tenants
    slot = future_slot(days=3, hour=12)
    first = book(client, t["headers_a"], t["lead_a"], t["property_a"], slot)
    assert first.status_code == 201, first.text
    again = book(client, t["headers_a"], t["lead_a"], t["property_a"], slot)
    assert again.status_code == 409, again.text


def test_past_slot_422(client, two_tenants):
    t = two_tenants
    slot = datetime.now(timezone.utc) - timedelta(days=1)
    resp = book(client, t["headers_a"], t["lead_a"], t["property_a"], slot)
    assert resp.status_code == 422, resp.text


def test_other_tenant_lead_404(client, two_tenants):
    t = two_tenants
    resp = book(client, t["headers_a"], t["lead_b"], t["property_a"], future_slot(days=4))
    assert resp.status_code == 404, resp.text


def test_other_tenant_property_404(client, two_tenants):
    t = two_tenants
    resp = book(client, t["headers_a"], t["lead_a"], t["property_b"], future_slot(days=4))
    assert resp.status_code == 404, resp.text


def test_missing_lead_and_property_404(client, two_tenants):
    t = two_tenants
    missing = 999999999
    resp = book(client, t["headers_a"], missing, t["property_a"], future_slot(days=4))
    assert resp.status_code == 404, resp.text
    resp = book(client, t["headers_a"], t["lead_a"], missing, future_slot(days=4))
    assert resp.status_code == 404, resp.text


def test_list_that_day_tenant_scoped(client, two_tenants):
    t = two_tenants
    slot = future_slot(days=5, hour=10)
    booked_a = book(client, t["headers_a"], t["lead_a"], t["property_a"], slot)
    assert booked_a.status_code == 201, booked_a.text
    booked_b = book(client, t["headers_b"], t["lead_b"], t["property_b"], slot)
    assert booked_b.status_code == 201, booked_b.text

    day = slot.date().isoformat()
    resp = client.get("/api/visits", headers=t["headers_a"], params={"day": day})
    assert resp.status_code == 200, resp.text
    visits = resp.json()["visits"]
    assert [v["id"] for v in visits] == [booked_a.json()["id"]]
    assert all(v["tenant_id"] == t["tenant_a"] for v in visits)

    resp_b = client.get("/api/visits", headers=t["headers_b"], params={"day": day})
    assert [v["id"] for v in resp_b.json()["visits"]] == [booked_b.json()["id"]]

    other_day = (slot + timedelta(days=1)).date().isoformat()
    resp_other = client.get(
        "/api/visits", headers=t["headers_a"], params={"day": other_day})
    assert resp_other.json()["visits"] == []


def test_unauthenticated_401(client, two_tenants):
    t = two_tenants
    resp = book(client, {}, t["lead_a"], t["property_a"], future_slot(days=6))
    assert resp.status_code == 401, resp.text
    resp = client.get("/api/visits", params={"day": future_slot(days=6).date().isoformat()})
    assert resp.status_code == 401, resp.text
