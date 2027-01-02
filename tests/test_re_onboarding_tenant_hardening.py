"""Real-estate onboarding + tenant hardening.

industry=real_estate + company name must create a tenant with the full
pack roster (pack departments + Social Media/Ads/SEO extras), honest
blank KPIs, and zero demo (Ghar Leads) data. Create, activate and
pack-switch seed the same roster; tenants never see each other's rows.
"""
import uuid

from sqlalchemy import func, select

from app.company.structure import extra_departments
from app.db import SessionLocal
from app.leads import Lead
from app.models import Agent, Approval, Tenant, WorkflowRun
from app.packs import load_pack

ACTIVATE = "/api/tenants/me/onboarding/activate"
BLANK_KPIS = {"leads_new": 0, "visits_booked": 0,
              "first_reply_seconds": None, "cost_per_lead": None,
              "leads_total": 0, "revenue_amount": None}


def register(client, company):
    email = "re-hard-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": company,
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return {"Authorization": "Bearer " + body["token"]}, body["tenant_id"]


def expected_roster():
    pack = load_pack("real_estate")
    departments = pack["departments"] + extra_departments("real_estate")
    return departments, {(d["key"], spec["name"]) for d in departments
                         for spec in d["agents"]}


def count(model, tenant_id, *where):
    with SessionLocal() as db:
        return int(db.scalar(select(func.count()).select_from(model)
                             .where(model.tenant_id == tenant_id, *where)) or 0)


def assert_blank_kpis(kpis):
    for key, value in BLANK_KPIS.items():
        assert kpis[key] == value, (key, kpis)


def test_create_real_estate_tenant_full_roster_blank_kpis_no_demo_data(client):
    headers, _registered = register(client, "Owner Co")
    name = "Sharma Properties %s" % uuid.uuid4().hex[:6]
    # Hyphenated industry slug is accepted like register/activate.
    resp = client.post("/api/tenants", headers=headers,
                       json={"name": name, "pack_key": "real-estate"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    departments, roster = expected_roster()
    assert body["name"] == name and body["pack_key"] == "real_estate"
    assert body["departments"] == len(departments) == 9
    assert body["department_keys"] == [d["key"] for d in departments]
    assert body["agents"] == len(roster) == 36
    assert_blank_kpis(body["kpis"])
    tenant_id = body["tenant_id"]
    with SessionLocal() as db:
        rows = {(a.department, a.name) for a in db.scalars(
            select(Agent).where(Agent.tenant_id == tenant_id))}
        assert rows == roster
        tenant = db.get(Tenant, tenant_id)
        assert tenant.name == name and tenant.pack_key == "real_estate"
    # No demo seed data rides along into the new tenant.
    assert count(Lead, tenant_id) == 0
    assert count(Approval, tenant_id) == 0
    assert count(WorkflowRun, tenant_id) == 0
    # ...while the demo tenant really does hold demo leads, so the
    # zero above proves isolation, not an empty database.
    with SessionLocal() as db:
        demo = db.scalar(select(Tenant).where(Tenant.slug == "demo"))
        assert demo is not None
        demo_leads = int(db.scalar(
            select(func.count()).select_from(Lead).where(
                Lead.tenant_id == demo.id,
                Lead.source.like("demo-seed:%"))) or 0)
    assert demo_leads > 0
    # Own overview: own name, zeroed business strip, no Ghar Leads.
    me = client.get("/api/tenants/me",
                    headers={**headers, "X-Tenant-Id": str(tenant_id)})
    assert me.status_code == 200, me.text
    assert me.json()["name"] == name
    assert_blank_kpis(me.json()["kpis"])
    assert {d["key"] for d in me.json()["departments"]} == \
        {d["key"] for d in departments}
    overview = client.get("/api/company/overview",
                          headers={**headers, "X-Tenant-Id": str(tenant_id)})
    assert overview.status_code == 200, overview.text
    payload = overview.json()
    assert payload["company"]["name"] == name
    assert "Ghar Leads" not in overview.text
    assert payload["business"]["leads_total"] == 0
    assert payload["business"]["revenue_amount"] is None
    assert payload["recent_activity"] == []
    assert {d["key"]: d["count"] for d in payload["departments"]} == \
        {d["key"]: len(d["agents"]) for d in departments}


def test_activate_real_estate_same_roster_and_blank_kpis(client):
    company = "Verma Estates %s" % uuid.uuid4().hex[:6]
    headers, tenant_id = register(client, company)
    resp = client.post(ACTIVATE, headers=headers, json={
        "industry": "real_estate", "organization_name": company})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    departments, roster = expected_roster()
    assert body["status"] == "activated" and body["pack_key"] == "real_estate"
    assert body["departments_seeded"] == len(departments)
    assert body["agents_seeded"] == body["agents_total"] == len(roster)
    assert_blank_kpis(body["kpis"])
    assert count(Lead, tenant_id) == 0
    assert count(WorkflowRun, tenant_id) == 0


def test_tenant_isolation_kpis_and_roster(client):
    headers_a, _ = register(client, "Alpha Realty")
    name_a = "Alpha Realty %s" % uuid.uuid4().hex[:6]
    a = client.post("/api/tenants", headers=headers_a,
                    json={"name": name_a, "pack_key": "real_estate"}).json()
    headers_b, registered_b = register(client, "Beta Realty")
    name_b = "Beta Realty %s" % uuid.uuid4().hex[:6]
    b = client.post("/api/tenants", headers=headers_b,
                    json={"name": name_b, "pack_key": "real_estate"}).json()
    # One real lead lands in tenant A only.
    with SessionLocal() as db:
        db.add(Lead(tenant_id=a["tenant_id"], name="Real Buyer",
                    phone="9812345678", source="walk-in",
                    message="2BHK enquiry"))
        db.commit()
    me_b = client.get("/api/tenants/me",
                      headers={**headers_b, "X-Tenant-Id": str(b["tenant_id"])})
    assert me_b.status_code == 200, me_b.text
    assert me_b.json()["name"] == name_b
    assert_blank_kpis(me_b.json()["kpis"])  # A's lead never leaks into B
    me_a = client.get("/api/tenants/me",
                      headers={**headers_a, "X-Tenant-Id": str(a["tenant_id"])})
    assert me_a.json()["kpis"]["leads_new"] == 1
    assert me_a.json()["kpis"]["leads_total"] == 1
    # Forged tenant header from B never selects A.
    forged = client.get("/api/tenants/me",
                        headers={**headers_b,
                                 "X-Tenant-Id": str(a["tenant_id"])})
    assert forged.status_code == 200, forged.text
    # Falls back to B's own first membership, never to A.
    assert forged.json()["tenant_id"] == registered_b != a["tenant_id"]


def test_blank_state_before_activation_is_honest(client):
    company = "Blank State Realty %s" % uuid.uuid4().hex[:6]
    headers, tenant_id = register(client, company)
    # Registered but not activated: pack departments show empty, agents
    # and KPIs are honestly blank, nothing demo is borrowed.
    me = client.get("/api/tenants/me", headers=headers)
    assert me.status_code == 200, me.text
    body = me.json()
    pack = load_pack("real_estate")
    assert body["tenant_id"] == tenant_id and body["name"] == company
    assert body["pack_key"] == "real_estate"
    assert body["agents"] == []
    assert [(d["key"], d["name"], d["agents"]) for d in body["departments"]] == \
        [(d["key"], d["name"], []) for d in pack["departments"]]
    assert_blank_kpis(body["kpis"])
    overview = client.get("/api/company/overview", headers=headers)
    assert overview.status_code == 200, overview.text
    payload = overview.json()
    assert payload["company"]["name"] == company
    assert "Ghar Leads" not in overview.text
    assert payload["business"]["leads_total"] == 0
    assert payload["business"]["revenue_amount"] is None
    assert payload["recent_activity"] == []
    assert all(d["count"] == 0 for d in payload["departments"])


def test_demo_slug_is_reserved_for_real_tenants(client):
    headers, _ = register(client, "Reserved Co")
    for name in ("Demo", "Demo Clinic %s" % uuid.uuid4().hex[:6]):
        resp = client.post("/api/tenants", headers=headers,
                           json={"name": name, "pack_key": "real_estate"})
        assert resp.status_code == 409, (name, resp.text)
        assert "reserved" in resp.json()["detail"]
