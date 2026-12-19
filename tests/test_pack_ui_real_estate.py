import json
from pathlib import Path

import pytest

from app.packs import PACK_DIR, PackError, load_pack
from app.packs import ui


def test_real_estate_ui_profile_matches_pack():
    slug = 'real_estate'
    pack = load_pack(slug)
    profile = json.loads((Path(PACK_DIR) / "ui" / f"{slug}.json").read_text(encoding="utf-8"))

    assert set(profile) == {"pack_key", "dashboard_title", "leads", "department_labels", "kpi_labels"}
    assert profile["pack_key"] == pack["key"] == slug
    assert profile["dashboard_title"] == 'Property office'
    assert set(profile["leads"]) == {"title", "empty_title", "empty_description"}
    assert profile["leads"]["title"] == 'Property enquiries'
    assert set(profile["department_labels"]) == {department["key"] for department in pack["departments"]}
    assert set(profile["kpi_labels"]) == {kpi["key"] if isinstance(kpi, dict) else kpi for kpi in pack["kpis"]}
    for group in ("leads", "department_labels", "kpi_labels"):
        for key, label in profile[group].items():
            limit = 140 if key == "empty_description" else 60
            assert isinstance(label, str) and 0 < len(label) <= limit and label.strip() == label
            assert all(char.isprintable() and char not in "<>" for char in label)



def test_ui_loader_matches_real_pack_profile():
    slug = "real_estate"
    raw = (Path(PACK_DIR) / "ui" / f"{slug}.json").read_text(encoding="utf-8")
    assert ui.load_ui_profile(slug) == json.loads(raw)


def test_ui_loader_allows_known_pack_without_a_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(ui, "UI_DIR", tmp_path)
    assert ui.load_ui_profile("real_estate") is None


@pytest.mark.parametrize("slug", ["../clinic", "not_a_pack", "", None])
def test_ui_loader_rejects_invalid_or_unknown_slug(slug):
    with pytest.raises(PackError):
        ui.load_ui_profile(slug)


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("pack_key", "clinic"),
        ("dashboard_title", "<strong>Not plain text</strong>"),
        ("leads", {"title": "Missing empty copy"}),
        ("department_labels", {"invented": "Invented department"}),
        ("kpi_labels", {"invented": "Invented metric"}),
    ],
)
def test_ui_loader_rejects_invalid_profile(tmp_path, monkeypatch, field, bad_value):
    slug = "real_estate"
    profile = ui.load_ui_profile(slug)
    profile[field] = bad_value
    (tmp_path / f"{slug}.json").write_text(json.dumps(profile), encoding="utf-8")
    monkeypatch.setattr(ui, "UI_DIR", tmp_path)
    with pytest.raises(PackError):
        ui.load_ui_profile(slug)


@pytest.mark.parametrize("invalid_json", ["{", '{"pack_key":"real_estate","pack_key":"real_estate"}'])
def test_ui_loader_rejects_invalid_json(tmp_path, monkeypatch, invalid_json):
    (tmp_path / "real_estate.json").write_text(invalid_json, encoding="utf-8")
    monkeypatch.setattr(ui, "UI_DIR", tmp_path)
    with pytest.raises(PackError, match="invalid UI profile JSON"):
        ui.load_ui_profile("real_estate")
