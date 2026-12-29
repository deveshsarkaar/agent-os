"""M-PROD-11: industry-demo wiring (services/about/activity/KPI aliases).

/api/industry-demo?pack= and /api/company/overview?pack= must show the
same pack surface and the same strip numbers; untracked revenue is
null, never a fabricated 0.
"""
import pytest

from app.packs import list_packs, load_pack

PACKS = ["healthcare", "car_dealer", "real_estate"]


@pytest.mark.parametrize("pack_key", PACKS)
def test_industry_demo_matches_company_overview(client, pack_key):
    demo = client.get("/api/industry-demo?pack=%s" % pack_key).json()
    overview = client.get(
        "/api/company/overview?pack=%s" % pack_key).json()
    assert demo["pack"] == overview["pack"] == pack_key
    # Enriched company block: nothing empty.
    for field in ("tagline", "about", "overview_copy"):
        assert demo["company"][field], (pack_key, field)
        assert demo["company"][field] == overview["company"][field]
    # Services ride along, identical on both surfaces.
    assert demo["services"] == overview["services"]
    assert demo["services"]
    assert all(set(s) == {"key", "title", "desc", "icon"}
               and all(s.values()) for s in demo["services"])
    assert demo["company"]["services"] == demo["services"]
    # Pack-scoped recent activity, real rows only.
    assert isinstance(demo["recent_activity"], list)
    dept_keys = {d["key"] for d in load_pack(pack_key)["departments"]}
    assert all(row["department"] in dept_keys
               for row in demo["recent_activity"])
    # KPI aliases: same numbers as the overview business strip.
    assert demo["kpis"]["leads_total"] == \
        overview["business"]["leads_total"]
    assert demo["kpis"]["leads_total"] == overview["kpis"]["leads_total"]
    assert isinstance(demo["kpis"]["leads_total"], int)
    assert demo["kpis"]["revenue_amount"] == \
        overview["business"]["revenue_amount"]
    assert demo["kpis"]["revenue_amount"] == \
        overview["kpis"]["revenue_amount"]
    # Original pack KPI keys are kept beside the aliases.
    pack = load_pack(pack_key)
    for kpi in pack.get("kpis", []):
        key = kpi if isinstance(kpi, str) else kpi["key"]
        assert key in demo["kpis"], (pack_key, key)


def test_healthcare_untracked_revenue_is_null(client):
    demo = client.get("/api/industry-demo?pack=healthcare").json()
    assert len(demo["agents"]) == 5
    assert demo["kpis"]["revenue_amount"] is None
    assert demo["kpis"]["no_show_rate"] is None


def test_real_estate_default_payload_keys_preserved(client):
    default = client.get("/api/industry-demo").json()
    assert default["pack"] == "real_estate"
    assert default["company"]["name"] == "Ghar Leads"
    assert len(default["agents"]) == 30
    # Legacy keys all still present; wiring only adds.
    for key in ("pack", "company", "departments", "agents", "kpis",
                "connectors", "templates", "pending"):
        assert key in default, key
    assert default["company"]["tagline"]
    assert default["services"] and default["recent_activity"] is not None


def test_every_pack_industry_demo_services_and_about(client):
    for pack_key in list_packs():
        demo = client.get(
            "/api/industry-demo?pack=%s" % pack_key).json()
        assert demo["services"], pack_key
        assert demo["company"]["tagline"], pack_key
        assert demo["company"]["about"], pack_key
        assert isinstance(demo["recent_activity"], list), pack_key
        assert "leads_total" in demo["kpis"], pack_key
        assert "revenue_amount" in demo["kpis"], pack_key


def test_tenant_none_degrades_honestly():
    # Non-demo unseeded pack: no crash, no fabricated numbers.
    from app.company.pack_surface import recent_activity_for
    from app.reports.pack_kpis import business_strip, with_kpi_aliases
    pack = load_pack("healthcare")
    assert recent_activity_for(None, None, pack) == []
    strip = business_strip(None, None)
    assert strip["leads_total"] is None
    assert strip["revenue_amount"] is None
    kpis = with_kpi_aliases({"appointments_booked": None}, strip)
    assert kpis["leads_total"] is None and kpis["revenue_amount"] is None
