"""Top-5 industry packs: workflow_config schema + validation CLI.

Clinic, coaching, restaurant, legal (the law pack) and ecommerce each carry
a ``workflow_config`` section in the generic schema
``{pack_id, industry, version, agents, tools, kpis, workflows}`` inside the
installed pack format. These tests pin that section and the standalone
validator in ``app.packs.validate`` (no workflow engine involved).
"""
import copy
import json
from pathlib import Path

import pytest

from app.packs import load_pack, validate_pack
from app.packs.validate import (
    INDUSTRY_PACKS,
    main,
    validate_pack_data,
    validate_workflow_config,
)

PACK_DIR = Path(__file__).resolve().parents[1] / "app" / "packs"
EXPECTED_INDUSTRY = {
    "clinic": "clinic",
    "coaching": "coaching",
    "restaurant": "restaurant",
    "legal": "law",
    "ecommerce": "ecommerce",
}


def pack(key):
    return json.loads((PACK_DIR / (key + ".json")).read_text(encoding="utf-8"))


@pytest.mark.parametrize("key", INDUSTRY_PACKS)
def test_industry_pack_validates(key):
    data = pack(key)
    assert validate_pack_data(data, stem=key, require_workflows=True) == []
    # The installed loader/validator still accepts the pack unchanged.
    assert validate_pack(load_pack(key))["key"] == key


@pytest.mark.parametrize("key", INDUSTRY_PACKS)
def test_workflow_config_shape_and_roster(key):
    data = pack(key)
    config = data["workflow_config"]
    assert set(config) == {"pack_id", "industry", "version", "agents",
                           "tools", "kpis", "workflows"}
    assert config["pack_id"] == key
    assert config["industry"] == EXPECTED_INDUSTRY[key]
    assert config["version"] == data["version"]
    roster = {agent["id"]: agent for dept in data["departments"]
              for agent in dept["agents"]}
    assert {agent["id"] for agent in config["agents"]} == set(roster)
    for agent in config["agents"]:
        assert set(agent) == {"id", "name", "role", "tools", "kpis"}
        assert agent["name"] == roster[agent["id"]]["name"]
        assert agent["role"] == roster[agent["id"]]["role"]
    for tool in config["tools"]:
        assert set(tool) == {"id", "name", "description"}
    pack_kpis = {kpi if isinstance(kpi, str) else kpi["key"]
                 for kpi in data["kpis"]}
    assert {kpi["id"] for kpi in config["kpis"]} <= pack_kpis
    for kpi in config["kpis"]:
        assert set(kpi) == {"id", "name", "target"}
        assert isinstance(kpi["target"], (int, float))
    assert len(config["workflows"]) >= 3
    used_agents = set()
    for workflow in config["workflows"]:
        assert set(workflow) == {"id", "name", "steps"}
        steps = workflow["steps"]
        assert len(steps) >= 2
        for index, step in enumerate(steps):
            assert set(step) == {"id", "agent", "tool", "next"}
            used_agents.add(step["agent"])
            expected_next = steps[index + 1]["id"] \
                if index + 1 < len(steps) else None
            assert step["next"] == expected_next
    assert used_agents == set(roster)


def test_cli_defaults_to_five_industry_packs(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    for key in INDUSTRY_PACKS:
        assert key + ".json" in out


def test_cli_exit_codes(tmp_path, capsys):
    good = tmp_path / "clinic.json"
    good.write_text(json.dumps(pack("clinic")), encoding="utf-8")
    assert main(["--require-workflows", str(good)]) == 0

    broken = pack("clinic")
    broken["workflow_config"]["workflows"][0]["steps"][0]["agent"] = "ghost"
    bad = tmp_path / "broken.json"
    bad.write_text(json.dumps(broken), encoding="utf-8")
    assert main([str(bad)]) == 1
    assert "unknown agent" in capsys.readouterr().err

    assert main([str(tmp_path / "missing.json")]) == 2
    not_json = tmp_path / "not_json.json"
    not_json.write_text("{nope", encoding="utf-8")
    assert main([str(not_json)]) == 2


def test_cli_require_workflows_flag(tmp_path):
    path = tmp_path / "hospitality.json"
    path.write_text((PACK_DIR / "hospitality.json").read_text(encoding="utf-8"),
                    encoding="utf-8")
    assert main([str(path)]) == 0
    assert main(["--require-workflows", str(path)]) == 1


def mutated(mutator):
    data = copy.deepcopy(pack("restaurant"))
    mutator(data["workflow_config"])
    return validate_pack_data(data, stem="restaurant", require_workflows=True)


@pytest.mark.parametrize("mutator,fragment", [
    (lambda c: c.pop("industry"), "missing industry"),
    (lambda c: c.update(version="1.0"), "version must be semver"),
    (lambda c: c.update(pack_id="cafe"), "does not match pack key"),
    (lambda c: c["agents"].append(dict(c["agents"][0])),
     "duplicate workflow_config.agents id"),
    (lambda c: c["tools"].append(dict(c["tools"][0])),
     "duplicate workflow_config.tools id"),
    (lambda c: c["kpis"].append(dict(c["kpis"][0])),
     "duplicate workflow_config.kpis id"),
    (lambda c: c["workflows"].append(copy.deepcopy(c["workflows"][0])),
     "duplicate workflow_config.workflows id"),
    (lambda c: c["workflows"][0]["steps"].append(
        dict(c["workflows"][0]["steps"][0])), "duplicate"),
    (lambda c: c["agents"][0].update(tools=["ghost_tool"]),
     "references unknown id: ghost_tool"),
    (lambda c: c["agents"][0].update(kpis=["ghost_kpi"]),
     "references unknown id: ghost_kpi"),
    (lambda c: c["agents"][0].update(id="restaurant_ghost"),
     "is not in departments"),
    (lambda c: c["kpis"][0].update(id="ghost_kpi"),
     "is not in pack kpis"),
    (lambda c: c["kpis"][0].update(target="many"), "target must be a number"),
    (lambda c: c["tools"][0].pop("description"), "missing description"),
    (lambda c: c["workflows"][0]["steps"][0].update(agent="ghost"),
     "references unknown agent"),
    (lambda c: c["workflows"][0]["steps"][0].update(tool="ghost"),
     "references unknown tool"),
    (lambda c: c["workflows"][0]["steps"][0].update(next="ghost_step"),
     "next points at unknown step"),
    (lambda c: c["workflows"][0]["steps"][0].pop("next"),
     "missing next pointer"),
    (lambda c: c["workflows"][0]["steps"][-1].update(
        next=c["workflows"][0]["steps"][0]["id"]), "cycles"),
    (lambda c: c["workflows"][0]["steps"][0].update(next=None),
     "unreachable"),
    (lambda c: c.update(agents=[]), "agents must be a non-empty list"),
    (lambda c: c["agents"][0].pop("role"), "missing role"),
])
def test_invalid_workflow_config_fails(mutator, fragment):
    errors = mutated(mutator)
    assert any(fragment in error for error in errors), errors


@pytest.mark.parametrize("mutator,fragment", [
    (lambda p: p.pop("name"), "pack missing name"),
    (lambda p: p.update(key="cafe"), "does not match file name"),
    (lambda p: p["departments"].append(copy.deepcopy(p["departments"][0])),
     "duplicate department key"),
    (lambda p: p["activities"][0].update(departments=["ghost_dept"]),
     "references unknown id: ghost_dept"),
    (lambda p: p.update(compliance_keywords=["legal"]),
     "compliance_keywords missing"),
    (lambda p: p.pop("workflow_config"), "missing workflow_config"),
])
def test_invalid_installed_pack_fails(mutator, fragment):
    data = copy.deepcopy(pack("restaurant"))
    mutator(data)
    errors = validate_pack_data(data, stem="restaurant",
                                require_workflows=True)
    assert any(fragment in error for error in errors), errors


def test_standalone_generic_pack_validates():
    config = copy.deepcopy(pack("legal")["workflow_config"])
    assert validate_workflow_config(config) == []
    assert validate_pack_data(config) == []
    config["workflows"][0]["steps"][0]["next"] = "nowhere"
    errors = validate_pack_data(config)
    assert any("next points at unknown step" in e for e in errors)


def test_restaurant_pack_is_installed_format():
    data = pack("restaurant")
    assert data["key"] == "restaurant"
    assert data["name"] == "Restaurants"
    assert {dept["key"] for dept in data["departments"]} == {
        "reservations", "orders", "kitchen", "billing", "feedback"}
    assert data["policy"]["outbound_approval_required"] is True
    assert data["policy"]["escalation_before_activity"] is True
    rules = {rule["key"] for rule in data["policy"]["escalation_rules"]}
    assert {"emergency", "food_safety", "refund_or_dispute"} <= rules
    text = json.dumps(data).lower()
    assert "allergen-free" in text  # only as a never-guarantee instruction
    assert "never guarantee allergen-free" in text
