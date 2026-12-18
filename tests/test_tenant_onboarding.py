import uuid

from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import Agent, Tenant
from app.packs import load_pack


def auth(client):
    email = "onboard-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": "Onboard Co",
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": "Bearer " + resp.json()["token"]}


def test_new_tenant_seeds_pack_agents(client):
    headers = auth(client)
    name = "Sharma Clinic %s" % uuid.uuid4().hex[:6]
    resp = client.post("/api/tenants", headers=headers,
                       json={"name": name, "pack_key": "clinic"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    pack = load_pack("clinic")
    expected_agents = sum(len(d["agents"]) for d in pack["departments"])
    assert body["agents"] == expected_agents
    assert body["departments"] == len(pack["departments"])
    with SessionLocal() as db:
        tenant = db.get(Tenant, body["tenant_id"])
        assert tenant is not None and tenant.slug == body["slug"]
        count = db.scalar(select(func.count()).select_from(Agent)
                          .where(Agent.tenant_id == tenant.id))
        assert count == expected_agents


def test_duplicate_slug_409_and_unknown_pack_404(client):
    headers = auth(client)
    name = "Dup Co %s" % uuid.uuid4().hex[:6]
    first = client.post("/api/tenants", headers=headers,
                        json={"name": name, "pack_key": "clinic"})
    assert first.status_code == 200, first.text
    again = client.post("/api/tenants", headers=headers,
                        json={"name": name, "pack_key": "clinic"})
    assert again.status_code == 409
    unknown = client.post("/api/tenants", headers=headers,
                          json={"name": name + " Two", "pack_key": "no-such-pack"})
    assert unknown.status_code == 404
