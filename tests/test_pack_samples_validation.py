"""Check every sample file against the loader and the real pack catalogue."""

import json
from pathlib import Path

import pytest

from app.packs import PACK_DIR, PackError, load_pack
from app.packs import samples as sample_loader


def test_all_sample_files_load_and_route_to_real_pack_roles():
    files = sorted((Path(PACK_DIR) / "samples").glob("*.json"))
    assert files
    declared_tests = set(Path(__file__).parent.glob("test_pack_samples_*.py")) - {Path(__file__)}
    assert {f"test_pack_samples_{path.stem}.py" for path in files} == {path.name for path in declared_tests}
    seen_ids = set()
    for path in files:
        slug = path.stem
        pack = load_pack(slug)
        assert pack["key"] == slug
        allowed_routes = {
            f"Route: {dept['name']} / {agent['role']}"
            for dept in pack["departments"]
            for agent in dept["agents"]
        }
        samples = sample_loader.load_samples(slug)
        assert len(samples) == 6, slug
        assert {sample["channel"] for sample in samples} == {"whatsapp", "web", "voice"}, slug
        assert {sample["language"] for sample in samples} == {"en", "hi", "hinglish"}, slug
        for sample in samples:
            sample_id = sample["id"]
            assert sample_id.startswith(f"{slug}_"), sample_id
            assert sample_id not in seen_ids, sample_id
            seen_ids.add(sample_id)
            routes = [point for point in sample["expected_reply_points"] if point.startswith("Route: ")]
            assert len(routes) == 1 and routes[0] in allowed_routes, (sample_id, routes)


def test_loader_blocks_paths_and_unknown_packs():
    for slug in ("../clinic", "clinic.json", "not_a_real_pack"):
        with pytest.raises(PackError):
            sample_loader.load_samples(slug)


def test_loader_distinguishes_missing_samples_from_bad_data(monkeypatch, tmp_path):
    monkeypatch.setattr(sample_loader, "SAMPLE_DIR", tmp_path)
    assert sample_loader.load_samples("clinic") == []
    path = tmp_path / "clinic.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(PackError, match="invalid sample JSON"):
        sample_loader.load_samples("clinic")
    path.write_text("[{}]", encoding="utf-8")
    with pytest.raises(PackError, match="six sample conversations"):
        sample_loader.load_samples("clinic")


@pytest.mark.parametrize(
    ("field", "bad_value", "message"),
    [
        ("id", "clinic_appointment_slot", "duplicate id"),
        ("channel", "email", "invalid channel"),
        ("language", "de", "invalid language"),
        ("incoming", [""], "invalid incoming"),
        ("expected_reply_points", ["only one point"], "invalid expected_reply_points"),
        ("must_not", [], "invalid must_not"),
    ],
)
def test_loader_rejects_invalid_conversation_fields(monkeypatch, tmp_path, field, bad_value, message):
    rows = sample_loader.load_samples("clinic")
    rows[0][field] = bad_value
    (tmp_path / "clinic.json").write_text(json.dumps(rows), encoding="utf-8")
    monkeypatch.setattr(sample_loader, "SAMPLE_DIR", tmp_path)
    with pytest.raises(PackError, match=message):
        sample_loader.load_samples("clinic")
