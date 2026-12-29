"""Onboarding activation API: POST /api/tenants/me/onboarding/activate.

Covers activate success (wizard payload), idempotent re-activate,
per-pack departments/agents seeded from real DB rows, unknown pack,
auth + cross-tenant denial, validation, other-pack data kept, and the
demo tenant refusing fake activation. No live network.
"""
import uuid

from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import Agent, AuditEvent, Tenant
from app.packs import load_pack

ACTIVATE = "/api/tenants/me/onboarding/activate"


def auth(client, industry="real-estate", company="Activate Co"):
    email = "activate-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": company,
        "industry": industry})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return {"Authorization": "Bearer " + body["token"]}, body["tenant_id"]


def wizard_payload(**overrides):
    payload = {
        "industry": "healthcare",
        "organization_name": "Sharma Clinic",
        "brand_name": "Sharma Clinic",
        "whatsapp_number": "+91 98765 43210",
        "category": "Clinic",
        "activities": ["appointments", "follow-ups"],
        "tools": ["WhatsApp"],
        "team_size": 4,
        "defaults_used": {"brand": False, "category": False,
                          "activities": False, "tools": False,
                          "team_size": False},
    }
    payload.update(overrides)
    return payload


def agent_count(tenant_id):
    with SessionLocal() as db:
        return int(db.scalar(select(func.count()).select_from(Agent)
                             .where(Agent.tenant_id == tenant_id)) or 0)


def test_activate_success_seeds_pack_departments_and_agents(client):
    headers, tenant_id = auth(client)
    assert agent_count(tenant_id) == 0  # register seeds no pack roster
    resp = client.post(ACTIVATE, headers=headers,
                       json=wizard_payload(pack_key="clinic"))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    pack = load_pack("clinic")
    expected_agents = sum(len(d["agents"]) for d in pack["departments"])
    assert body["ok"] is True and body["status"] == "activated"
    assert body["tenant_id"] == tenant_id
    assert body["tenant"]["name"] == "Sharma Clinic"
    assert body["pack"] == {"key": "clinic", "name": pack["name"],
                            "version": pack["version"]}
    assert body["pack_key"] == "clinic"
    assert body["departments_seeded"] == len(pack["departments"])
    assert [d["key"] for d in body["departments"]] == \
        [d["key"] for d in pack["departments"]]
    assert [d["name"] for d in body["departments"]] == \
        [d["name"] for d in pack["departments"]]
    assert sum(d["agents"] for d in body["departments"]) == expected_agents
    assert body["agents_added"] == expected_agents
    assert body["agents_seeded"] == expected_agents
    assert body["agents_total"] == expected_agents
    # Real DB rows, persisted activation state, audit trail.
    assert agent_count(tenant_id) == expected_agents
    with SessionLocal() as db:
        tenant = db.get(Tenant, tenant_id)
        assert tenant.pack_key == "clinic" and tenant.name == "Sharma Clinic"
        names = {a.name for a in db.scalars(
            select(Agent).where(Agent.tenant_id == tenant_id))}
        assert names == {spec["name"] for d in pack["departments"]
                         for spec in d["agents"]}
        audit = db.scalar(select(AuditEvent).where(
            AuditEvent.tenant_id == tenant_id,
            AuditEvent.action == "onboarding.activated"))
        assert audit is not None and audit.target == "clinic"
        assert "98765" not in audit.meta  # WhatsApp number itself not stored
    assert body["onboarding"]["whatsapp_number_present"] is True
    assert body["onboarding"]["team_size"] == 4


def test_register_same_pack_first_activation_is_activated(client):
    # FE-PROD-16: register stores pack_key=industry ("healthcare" is a
    # pack key verbatim) with 0 agents, so the first activation must
    # report "activated", not "already_active"; only a repeat does.
    headers, tenant_id = auth(client, industry="healthcare")
    with SessionLocal() as db:
        assert db.get(Tenant, tenant_id).pack_key == "healthcare"
    assert agent_count(tenant_id) == 0
    first = client.post(ACTIVATE, headers=headers, json=wizard_payload())
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "activated"
    assert first.json()["agents_added"] > 0
    again = client.post(ACTIVATE, headers=headers, json=wizard_payload())
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "already_active"
    assert again.json()["agents_added"] == 0
    with SessionLocal() as db:
        activated = list(db.scalars(select(AuditEvent).where(
            AuditEvent.tenant_id == tenant_id,
            AuditEvent.action == "onboarding.activated")))
    assert len(activated) == 1 and activated[0].target == "healthcare"


def test_activate_by_industry_slug_resolves_pack(client):
    headers, tenant_id = auth(client)
    resp = client.post(ACTIVATE, headers=headers, json=wizard_payload(
        industry="real-estate", organization_name="Ghar Brokerage",
        broker_count=7, team_size=None))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "activated" and body["pack_key"] == "real_estate"
    pack = load_pack("real_estate")
    from app.company.structure import extra_departments
    expected = sum(len(d["agents"]) for d in
                   pack["departments"] + extra_departments("real_estate"))
    assert body["agents_seeded"] == expected
    assert body["onboarding"]["broker_count"] == 7


def test_org_name_only_activation_succeeds_with_default_pack(client):
    # Sirf org name compulsory: no pack, no industry, no other fields.
    headers, tenant_id = auth(client)  # registered with real-estate
    resp = client.post(ACTIVATE, headers=headers,
                       json={"organization_name": "Sirf Naam Co"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "activated"
    # Tenant's existing pack (register industry) is the default.
    assert body["pack_key"] == "real_estate"
    assert body["name"] == "Sirf Naam Co"
    assert body["industry"] is None
    assert body["onboarding"]["brand_name"] is None
    assert body["onboarding"]["team_size"] is None
    assert body["agents_added"] == body["agents_seeded"] > 0
    assert agent_count(tenant_id) == body["agents_total"]


def test_real_estate_seeds_social_ads_seo_departments(client):
    headers, tenant_id = auth(client)
    resp = client.post(ACTIVATE, headers=headers, json={
        "organization_name": "Ghar Brokerage", "pack_key": "real_estate"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    departments = {d["key"]: d for d in body["departments"]}
    for key, name in (("social_media", "Social Media"), ("ads", "Ads"),
                      ("seo_aeo_geo_veo", "SEO/AEO/GEO/VEO")):
        assert key in departments, departments.keys()
        assert departments[key]["name"] == name
        assert departments[key]["agents"] == len(
            departments[key]["agent_names"]) > 0
    pack = load_pack("real_estate")
    assert {d["key"] for d in pack["departments"]} <= set(departments)
    assert body["departments_seeded"] == len(pack["departments"]) + 3
    # Seeded rows really exist in DB, and re-activate adds no duplicates.
    with SessionLocal() as db:
        db_departments = {a.department for a in db.scalars(
            select(Agent).where(Agent.tenant_id == tenant_id))}
    assert {"social_media", "ads", "seo_aeo_geo_veo"} <= db_departments
    before = agent_count(tenant_id)
    again = client.post(ACTIVATE, headers=headers, json={
        "organization_name": "Ghar Brokerage", "pack_key": "real_estate"})
    assert again.json()["status"] == "already_active"
    assert again.json()["agents_added"] == 0
    assert agent_count(tenant_id) == before


def test_reactivate_idempotent_no_duplicates(client):
    headers, tenant_id = auth(client)
    first = client.post(ACTIVATE, headers=headers,
                        json=wizard_payload(pack_key="clinic"))
    assert first.status_code == 200, first.text
    before = agent_count(tenant_id)
    again = client.post(ACTIVATE, headers=headers,
                        json=wizard_payload(pack_key="clinic"))
    assert again.status_code == 200, again.text
    body = again.json()
    assert body["status"] == "already_active"
    assert body["agents_added"] == 0
    assert body["agents_total"] == before
    assert agent_count(tenant_id) == before


def test_activate_other_pack_keeps_existing_pack_data(client):
    headers, tenant_id = auth(client)
    client.post(ACTIVATE, headers=headers, json=wizard_payload(pack_key="clinic"))
    clinic_agents = agent_count(tenant_id)
    resp = client.post(ACTIVATE, headers=headers, json=wizard_payload(
        pack_key="coaching", organization_name="Sharma Coaching"))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    coaching = load_pack("coaching")
    coaching_agents = sum(len(d["agents"]) for d in coaching["departments"])
    assert body["status"] == "activated" and body["pack_key"] == "coaching"
    # Old pack rows kept, new pack rows added, counts are real DB totals.
    assert body["agents_total"] == clinic_agents + coaching_agents
    assert agent_count(tenant_id) == clinic_agents + coaching_agents
    with SessionLocal() as db:
        departments = {a.department for a in db.scalars(
            select(Agent).where(Agent.tenant_id == tenant_id))}
    assert {d["key"] for d in load_pack("clinic")["departments"]} <= departments


def test_unknown_pack_and_unknown_industry_404(client):
    headers, tenant_id = auth(client)
    assert client.post(ACTIVATE, headers=headers, json=wizard_payload(
        pack_key="no-such-pack")).status_code == 404
    assert client.post(ACTIVATE, headers=headers, json=wizard_payload(
        industry="no-such-industry")).status_code == 404
    assert agent_count(tenant_id) == 0  # nothing seeded on failure


def test_validation_422(client):
    headers, _tenant_id = auth(client)
    # Missing compulsory organization_name.
    payload = wizard_payload(pack_key="clinic")
    del payload["organization_name"]
    assert client.post(ACTIVATE, headers=headers,
                       json=payload).status_code == 422
    # Blank organization_name.
    assert client.post(ACTIVATE, headers=headers, json=wizard_payload(
        pack_key="clinic", organization_name="   ")).status_code == 422
    # Neither pack_key nor industry is fine (pack defaults), and the
    # wizard "other" industry falls through to the default pack too.
    resp = client.post(ACTIVATE, headers=headers, json=wizard_payload(
        industry=None))
    assert resp.status_code == 200, resp.text
    resp = client.post(ACTIVATE, headers=headers, json=wizard_payload(
        industry="other", custom_industry_name="Pet grooming"))
    assert resp.status_code == 200, resp.text
    assert resp.json()["onboarding"]["custom_industry_name"] == "Pet grooming"
    # Invalid field values.
    assert client.post(ACTIVATE, headers=headers, json=wizard_payload(
        pack_key="clinic", team_size=0)).status_code == 422
    assert client.post(ACTIVATE, headers=headers, json=wizard_payload(
        pack_key="clinic", whatsapp_number="call-me")).status_code == 422
    assert client.post(ACTIVATE, headers=headers, json=wizard_payload(
        pack_key="clinic", activities="appointments")).status_code == 422


def test_auth_required_and_cross_tenant_denied(client):
    headers, tenant_id = auth(client)
    # No bearer token: write never falls back to demo-read.
    assert client.post(ACTIVATE, json=wizard_payload(
        pack_key="clinic")).status_code == 401
    # Payload naming another tenant is denied outright.
    other_headers, other_tenant_id = auth(client, company="Other Co")
    resp = client.post(ACTIVATE, headers=other_headers, json=wizard_payload(
        pack_key="clinic", tenant_id=tenant_id))
    assert resp.status_code == 403
    assert agent_count(tenant_id) == 0
    # Forged X-Tenant-Id never selects another tenant: the caller's own
    # tenant is activated instead, the victim tenant stays untouched.
    resp = client.post(ACTIVATE, headers={**other_headers,
                                          "X-Tenant-Id": str(tenant_id)},
                       json=wizard_payload(pack_key="clinic"))
    assert resp.status_code == 200, resp.text
    assert resp.json()["tenant_id"] == other_tenant_id
    assert agent_count(tenant_id) == 0
    assert headers  # owner can still activate their own tenant afterwards
    resp = client.post(ACTIVATE, headers=headers,
                       json=wizard_payload(pack_key="clinic"))
    assert resp.status_code == 200 and resp.json()["tenant_id"] == tenant_id


def test_demo_tenant_cannot_be_activated(client):
    # Demo user token issued directly: /api/auth/login's EmailStr rejects
    # the seeded demo@agentos.local address, so HTTP login cannot reach it.
    from app.models import Membership
    from app.security import issue_token
    with SessionLocal() as db:
        demo = db.scalar(select(Tenant).where(Tenant.slug == "demo"))
        assert demo is not None
        demo_id, demo_pack = demo.id, demo.pack_key
        membership = db.scalar(select(Membership).where(
            Membership.tenant_id == demo_id))
        assert membership is not None
        headers = {"Authorization": "Bearer " + issue_token(membership.user_id)}
    before = agent_count(demo_id)
    resp = client.post(ACTIVATE, headers=headers,
                       json=wizard_payload(pack_key="clinic"))
    assert resp.status_code == 403
    assert agent_count(demo_id) == before
    with SessionLocal() as db:
        assert db.get(Tenant, demo_id).pack_key == demo_pack
