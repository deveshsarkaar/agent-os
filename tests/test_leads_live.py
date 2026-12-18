import uuid

from app.db import Base, SessionLocal, engine
from app.leads import Lead
from app.models import Tenant


def auth(client, company):
    email = "live-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": company,
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": "Bearer " + resp.json()["token"]}, resp.json()["tenant_id"]


def seed(tenant_id, name, phone):
    Base.metadata.create_all(bind=engine, tables=[Lead.__table__])
    with SessionLocal() as db:
        lead = Lead(tenant_id=tenant_id, name=name, phone=phone, source="portal")
        db.add(lead)
        db.commit()
        return lead.id


def test_leads_requires_auth(client):
    from app.config import settings
    object.__setattr__(settings, "demo_mode", False)
    try:
        assert client.get("/api/leads").status_code == 401
    finally:
        object.__setattr__(settings, "demo_mode", True)


def test_leads_only_own_tenant_newest_first(client):
    headers, tenant_id = auth(client, "Live A")
    _, other_id = auth(client, "Live B")
    first = seed(tenant_id, "Pehla", "9000000101")
    second = seed(tenant_id, "Doosra", "9000000102")
    foreign = seed(other_id, "Bahari", "9000000103")
    resp = client.get("/api/leads", headers=headers)
    assert resp.status_code == 200, resp.text
    ids = [row["id"] for row in resp.json()["leads"]]
    assert ids[:2] == [second, first]
    assert foreign not in ids
    assert all(row["tenant_id"] == tenant_id for row in resp.json()["leads"])


def test_leads_limit(client):
    headers, tenant_id = auth(client, "Live Limit")
    for i in range(3):
        seed(tenant_id, "Lead %d" % i, "90000002%02d" % i)
    resp = client.get("/api/leads?limit=2", headers=headers)
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["leads"]) == 2
    with SessionLocal() as db:
        assert db.get(Tenant, tenant_id) is not None
