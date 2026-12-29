"""M-PROD-10: pack-aware company workforce/overview + services/KPI aliases."""
from app.company.pack_surface import enrich_company, services_for
from app.packs import list_packs, load_pack

RE_DEPARTMENTS = {"leads", "calling", "followup", "crm", "outreach",
                  "content"}


def roster(key):
    pack = load_pack(key)
    return pack, [(dept["key"], spec) for dept in pack["departments"]
                  for spec in dept["agents"]]


# ------------------------------------------------------------------ default
def test_default_workforce_and_overview_unchanged(client):
    workforce = client.get("/api/company/workforce").json()
    assert workforce["company"]["name"] == "Ghar Leads"
    assert workforce["summary"]["total"] == 30
    assert {d["key"] for d in workforce["departments"]} == RE_DEPARTMENTS
    overview = client.get("/api/company/overview").json()
    assert overview["company"]["name"] == "Ghar Leads"
    assert {d["key"] for d in overview["departments"]} == RE_DEPARTMENTS
    assert "leads_total" in overview["business"]
    assert "revenue_amount" in overview["business"]


# ---------------------------------------------------------------- pack given
def test_workforce_pack_clinic_no_real_estate_leakage(client):
    pack, agents = roster("clinic")
    body = client.get("/api/company/workforce?pack=clinic").json()
    assert body["pack"] == "clinic"
    assert body["company"]["pack_key"] == "clinic"
    assert body["company"]["name"] != "Ghar Leads"
    assert [d["key"] for d in body["departments"]] == [
        d["key"] for d in pack["departments"]]
    # "followup" is a genuine clinic department too; RE-only keys absent.
    assert not ({d["key"] for d in body["departments"]}
                & (RE_DEPARTMENTS - {"followup"}))
    assert body["summary"]["total"] == len(agents)
    assert [(e["department"], e["name"]) for e in body["employees"]] == [
        (dept, spec["name"]) for dept, spec in agents]
    assert all(e["gender"] in ("male", "female") and e["voice"]
               for e in body["employees"])


def test_overview_pack_healthcare_departments_agents_services(client):
    pack, agents = roster("healthcare")
    body = client.get("/api/company/overview?pack=healthcare").json()
    assert body["pack"] == "healthcare"
    assert {d["key"] for d in body["departments"]} == {
        d["key"] for d in pack["departments"]}
    assert sum(d["count"] for d in body["departments"]) == len(agents)
    assert len(body["agents"]) == len(agents) == 5
    assert body["company"]["tagline"]
    assert body["company"]["about"]
    assert body["company"]["overview_copy"] == body["company"]["about"]
    assert body["services"]
    assert all(set(s) == {"key", "title", "desc", "icon"}
               for s in body["services"])


def test_hyphen_slug_and_x_pack_header(client):
    body = client.get("/api/company/workforce?pack=marketing-agency").json()
    assert body["pack"] == "marketing_agency"
    body = client.get("/api/company/overview",
                      headers={"X-Pack": "clinic"}).json()
    assert body["pack"] == "clinic"
    # Query wins over header.
    body = client.get("/api/company/overview?pack=clinic",
                      headers={"X-Pack": "healthcare"}).json()
    assert body["pack"] == "clinic"


def test_unknown_pack_404(client):
    assert client.get(
        "/api/company/workforce?pack=nope_pack").status_code == 404
    assert client.get(
        "/api/company/overview?pack=nope-pack").status_code == 404


def test_recent_activity_is_pack_scoped(client):
    clinic = client.get("/api/company/overview?pack=clinic").json()
    clinic_depts = {d["key"] for d in load_pack("clinic")["departments"]}
    assert all(row["department"] in clinic_depts
               for row in clinic["recent_activity"])
    workforce = client.get("/api/company/workforce?pack=healthcare").json()
    health_depts = {d["key"]
                    for d in load_pack("healthcare")["departments"]}
    assert all(row["department"] in health_depts
               for row in workforce["recent_activity"])


# ------------------------------------------------------- services/about/KPIs
def test_every_pack_has_services_and_about():
    for key in list_packs():
        pack = load_pack(key)
        services = services_for(pack)
        assert services, key
        assert all(s["key"] and s["title"] and s["desc"] and s["icon"]
                   for s in services), key
        company = enrich_company(pack)
        assert company["tagline"], key
        assert company["about"] and company["overview_copy"], key
        assert company["services"] == services, key


def test_kpi_aliases_real_or_null_never_fake(client):
    body = client.get("/api/company/overview?pack=clinic").json()
    kpis = body["kpis"]
    # Original pack keys kept.
    assert "appointments_booked" in kpis
    assert "no_show_rate" in kpis
    # Strip aliases present, matching the business block exactly.
    assert kpis["leads_total"] == body["business"]["leads_total"]
    assert isinstance(kpis["leads_total"], int)
    assert kpis["revenue_amount"] == body["business"]["revenue_amount"]
    # Untracked metrics stay null, never a fabricated 0.
    assert kpis["no_show_rate"] is None
    workforce = client.get("/api/company/workforce?pack=healthcare").json()
    assert workforce["kpis"]["leads_total"] == \
        body["business"]["leads_total"] or \
        isinstance(workforce["kpis"]["leads_total"], int)
    assert "pending_approvals" in workforce["kpis"]
    assert workforce["kpis"].get("approvals_waiting") == \
        workforce["kpis"]["pending_approvals"]


# ------------------------------------------------------------ roster coverage
def test_every_pack_every_department_has_agents():
    for key in list_packs():
        pack = load_pack(key)
        assert pack["departments"], key
        for dept in pack["departments"]:
            assert dept["agents"], (key, dept["key"])
            for spec in dept["agents"]:
                assert spec["name"] and spec["role"], (key, dept["key"])


def test_healthcare_roster_no_longer_three_agents(client):
    pack, agents = roster("healthcare")
    assert len(pack["departments"]) == 5
    assert len(agents) == 5
    body = client.get("/api/industry-demo?pack=healthcare").json()
    assert len(body["agents"]) == 5
    assert {d["key"] for d in body["departments"]} == {
        d["key"] for d in pack["departments"]}
    # Idempotent seed: a second read adds nobody.
    again = client.get("/api/company/workforce?pack=healthcare").json()
    assert again["summary"]["total"] == 5
