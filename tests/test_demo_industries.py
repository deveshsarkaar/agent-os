"""M-PROD-02: pack-aware bootstrap/kpis/agents/departments + industry-demo."""
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db import Base
from app.demo.industries import (demo_tenant_slug, ensure_pack_demo,
                                 kpi_keys)
from app.leads import Lead
from app.models import Agent, Approval, Tenant
from app.packs import load_pack
from app.voice.profiles import VOICE_OPTIONS

LEGACY_BOOTSTRAP_KEYS = {"company", "departments", "agents", "connectors",
                         "templates", "pending"}
LEGACY_KPI_KEYS = {"leads_today", "leads_foot", "first_reply_seconds",
                   "visits_booked", "cost_per_lead", "approvals_waiting"}


def pack_roster(key):
    pack = load_pack(key)
    return pack, [(dept["key"], spec) for dept in pack["departments"]
                  for spec in dept["agents"]]


# ------------------------------------------------------------------ default
def test_default_bootstrap_unchanged_real_estate(client):
    body = client.get("/api/bootstrap").json()
    assert set(body) == LEGACY_BOOTSTRAP_KEYS
    assert body["company"]["name"] == "Ghar Leads"
    assert body["company"]["pack_key"] == "real_estate"
    assert len(body["agents"]) == 30
    assert {d["key"] for d in body["departments"]} == {
        "leads", "calling", "followup", "crm", "outreach", "content"}


def test_default_kpis_and_agents_unchanged(client):
    kpis = client.get("/api/kpis").json()
    assert set(kpis) == LEGACY_KPI_KEYS
    assert kpis["first_reply_seconds"] is None
    assert kpis["cost_per_lead"] is None
    agents = client.get("/api/agents").json()
    assert len(agents) == 30
    assert all(a["gender"] in ("male", "female") and a["voice"]
               for a in agents)


def test_default_departments(client):
    cards = client.get("/api/departments").json()
    assert {c["key"]: c["count"] for c in cards} == {
        "leads": 5, "calling": 5, "followup": 5, "crm": 5,
        "outreach": 5, "content": 5}


# ---------------------------------------------------------------- pack given
def test_bootstrap_pack_clinic_profile_departments_agents_kpis(client):
    pack, roster = pack_roster("clinic")
    body = client.get("/api/bootstrap?pack=clinic").json()
    assert body["pack"] == "clinic"
    assert body["company"]["pack_key"] == "clinic"
    assert body["company"]["industry_label"] == pack["name"]
    assert body["company"]["name"] != "Ghar Leads"
    assert [d["key"] for d in body["departments"]] == [
        d["key"] for d in pack["departments"]]
    assert [d["name"] for d in body["departments"]] == [
        d["name"] for d in pack["departments"]]
    assert sum(d["count"] for d in body["departments"]) == len(roster)
    assert [(a["department"], a["name"], a["role"])
            for a in body["agents"]] == [
        (dept, spec["name"], spec["role"]) for dept, spec in roster]
    assert set(kpi_keys(pack)) <= set(body["kpis"])  # + strip aliases (M-PROD-11)
    assert "leads_total" in body["kpis"] and "revenue_amount" in body["kpis"]


def test_agents_gender_voice_profile_per_pack(client):
    for key in ("clinic", "coaching", "it_services"):
        agents = client.get("/api/agents?pack=%s" % key).json()
        _, roster = pack_roster(key)
        assert len(agents) == len(roster), key
        for agent in agents:
            assert agent["gender"] in VOICE_OPTIONS, agent
            assert agent["voice"] in VOICE_OPTIONS[agent["gender"]], agent
            assert agent["department"] and agent["role"], agent


def test_departments_and_kpi_keys_per_pack(client):
    for key in ("clinic", "coaching", "retail"):
        pack, _ = pack_roster(key)
        cards = client.get("/api/departments?pack=%s" % key).json()
        assert [c["key"] for c in cards] == [
            d["key"] for d in pack["departments"]], key
        kpis = client.get("/api/kpis?pack=%s" % key).json()
        assert set(kpi_keys(pack)) <= set(kpis), key  # + strip aliases
        # Unrecorded metrics are null, never invented numbers.
        assert all(v is None or isinstance(v, (int, float))
                   for v in kpis.values()), key


def test_kpi_values_are_db_counts_or_null(client):
    clinic = client.get("/api/kpis?pack=clinic").json()
    assert isinstance(clinic["appointments_booked"], int)
    assert clinic["first_reply_seconds"] is None
    assert clinic["no_show_rate"] is None
    assert clinic["review_requests_sent"] is None
    real_estate = client.get("/api/kpis?pack=real_estate").json()
    assert {"leads_new", "first_reply_seconds", "visits_booked",
            "cost_per_lead", "leads_total", "revenue_amount"} <= set(real_estate)
    assert isinstance(real_estate["leads_new"], int)
    assert real_estate["leads_new"] >= 3  # seeded demo leads are real rows
    assert isinstance(real_estate["visits_booked"], int)
    assert real_estate["cost_per_lead"] is None


def test_hyphenated_industry_slug_aliases(client):
    body = client.get("/api/bootstrap?pack=marketing-agency").json()
    assert body["pack"] == "marketing_agency"
    assert body["company"]["pack_key"] == "marketing_agency"
    body = client.get("/api/industry-demo?pack=automotive-dealership").json()
    assert body["pack"] == "car_dealer"


# ------------------------------------------------------- header + precedence
def test_x_pack_header_and_query_precedence(client):
    by_header = client.get("/api/bootstrap",
                           headers={"X-Pack": "clinic"}).json()
    assert by_header["pack"] == "clinic"
    both = client.get("/api/bootstrap?pack=coaching",
                      headers={"X-Pack": "clinic"}).json()
    assert both["pack"] == "coaching"  # query wins over header
    kpis = client.get("/api/kpis", headers={"X-Pack": "clinic"}).json()
    assert set(kpi_keys(load_pack("clinic"))) <= set(kpis)
    agents = client.get("/api/agents", headers={"X-Pack": "clinic"}).json()
    assert {a["department"] for a in agents} == {
        d["key"] for d in load_pack("clinic")["departments"]}


# ------------------------------------------------------------ industry-demo
def test_industry_demo_combined_and_default(client):
    default = client.get("/api/industry-demo").json()
    assert default["pack"] == "real_estate"
    assert default["company"]["name"] == "Ghar Leads"
    assert len(default["agents"]) == 30
    assert set(kpi_keys(load_pack("real_estate"))) <= set(default["kpis"])

    clinic = client.get("/api/industry-demo?pack=clinic").json()
    assert clinic["pack"] == "clinic"
    assert clinic["company"]["pack_key"] == "clinic"
    assert clinic["departments"] and clinic["agents"] and clinic["kpis"]
    assert clinic["pending"]  # seeded parked approval run, tenant-scoped

    by_header = client.get("/api/industry-demo",
                           headers={"X-Pack": "retail"}).json()
    assert by_header["pack"] == "retail"


# ------------------------------------------------------------------- errors
@pytest.mark.parametrize("path", ["/api/bootstrap", "/api/kpis",
                                  "/api/agents", "/api/departments",
                                  "/api/industry-demo"])
def test_unknown_pack_is_clear_404(client, path):
    resp = client.get(path + "?pack=no-such-pack")
    assert resp.status_code == 404, resp.text
    assert "unknown pack" in resp.json()["detail"]
    resp = client.get(path, headers={"X-Pack": "nope_pack"})
    assert resp.status_code == 404, resp.text


# --------------------------------------------------------- public catalogues
def test_industries_and_packs_public_in_demo(client):
    industries = client.get("/api/industries")
    assert industries.status_code == 200
    by_slug = {row["slug"]: row for row in industries.json()}
    assert by_slug["real-estate"]["pack_key"] == "real_estate"
    assert by_slug["automotive-dealership"]["pack_key"] == "car_dealer"
    packs = client.get("/api/packs")
    assert packs.status_code == 200
    assert "clinic" in {row["key"] for row in packs.json()["packs"]}


# ------------------------------------------------- seed idempotency/isolation
@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine)() as session:
        yield session


def _count(db, model, *where):
    return db.scalar(select(func.count()).select_from(model).where(*where))


def test_seed_idempotent_no_duplicates_second_call(db):
    _, roster = pack_roster("clinic")
    tenant = ensure_pack_demo(db, "clinic")
    assert tenant.slug == demo_tenant_slug("clinic")
    assert tenant.pack_key == "clinic"
    before = {model: _count(db, model, model.tenant_id == tenant.id)
              for model in (Agent, Lead, Approval)}
    assert before[Agent] == len(roster)
    assert before[Lead] == 3 and before[Approval] == 1

    again = ensure_pack_demo(db, "clinic")
    assert again.id == tenant.id
    after = {model: _count(db, model, model.tenant_id == tenant.id)
             for model in (Agent, Lead, Approval)}
    assert after == before
    assert _count(db, Tenant, Tenant.slug == tenant.slug) == 1


def test_pack_tenants_isolated_no_cross_pack_leakage(db):
    clinic = ensure_pack_demo(db, "clinic")
    coaching = ensure_pack_demo(db, "coaching")
    assert clinic.id != coaching.id
    clinic_agents = {(a.department, a.name) for a in db.scalars(
        select(Agent).where(Agent.tenant_id == clinic.id))}
    coaching_agents = {(a.department, a.name) for a in db.scalars(
        select(Agent).where(Agent.tenant_id == coaching.id))}
    _, clinic_roster = pack_roster("clinic")
    _, coaching_roster = pack_roster("coaching")
    assert clinic_agents == {(d, s["name"]) for d, s in clinic_roster}
    assert coaching_agents == {(d, s["name"]) for d, s in coaching_roster}
    # Seeding one pack never deletes or rewrites another pack's tenant.
    ensure_pack_demo(db, "clinic")
    assert _count(db, Agent, Agent.tenant_id == coaching.id) == \
        len(coaching_roster)
    # The shared real-estate demo tenant is untouched by other packs.
    assert db.scalar(select(Tenant).where(
        Tenant.slug == settings.demo_tenant_slug)) is None


def test_http_pack_agents_do_not_leak_into_default(client):
    clinic = client.get("/api/agents?pack=clinic").json()
    default = client.get("/api/agents").json()
    clinic_triples = {(a["department"], a["name"], a["role"]) for a in clinic}
    default_triples = {(a["department"], a["name"], a["role"])
                       for a in default}
    assert len(default) == 30
    assert not (clinic_triples & default_triples)
    assert not ({a["id"] for a in clinic} & {a["id"] for a in default})
    assert {a["department"] for a in default} == {
        "leads", "calling", "followup", "crm", "outreach", "content"}
