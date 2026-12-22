import json
from pathlib import Path

from app.packs import PACK_DIR, load_pack


def test_search_visibility_agency_ui_profile_matches_pack():
    slug = 'search_visibility_agency'
    pack = load_pack(slug)
    profile = json.loads((Path(PACK_DIR) / "ui" / f"{slug}.json").read_text(encoding="utf-8"))

    assert set(profile) == {"pack_key", "dashboard_title", "leads", "department_labels", "kpi_labels"}
    assert profile["pack_key"] == pack["key"] == slug
    assert profile["dashboard_title"] == 'Search visibility desk'
    assert set(profile["leads"]) == {"title", "empty_title", "empty_description"}
    assert profile["leads"]["title"] == 'Visibility enquiries'
    assert set(profile["department_labels"]) == {department["key"] for department in pack["departments"]}
    assert set(profile["kpi_labels"]) == {kpi["key"] if isinstance(kpi, dict) else kpi for kpi in pack["kpis"]}
    for group in ("leads", "department_labels", "kpi_labels"):
        for key, label in profile[group].items():
            limit = 140 if key == "empty_description" else 60
            assert isinstance(label, str) and 0 < len(label) <= limit and label.strip() == label
            assert all(char.isprintable() and char not in "<>" for char in label)
