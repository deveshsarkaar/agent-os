"""Contract tests for the six packs that were reviewed by hand on 2026-12-18.

These six are the older packs whose JSON uses department ``key`` and agent
``name`` + ``role`` instead of explicit ids. The shape is what the core loader
falls back to, so the tests assert that shape rather than a fixed department
count: healthcare legitimately defines three departments and marketing agency
four, so a hard-coded five would fail on real data.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

PACK_DIR = Path(__file__).resolve().parents[1] / "app" / "packs"
LEGACY_PACKS = [
    "car_dealer",
    "clinic",
    "coaching",
    "healthcare",
    "marketing_agency",
    "real_estate",
]


def load(key: str) -> dict:
    path = PACK_DIR / (key + ".json")
    assert path.exists(), "pack file missing: %s" % path.name
    return json.loads(path.read_text(encoding="utf-8"))


def text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


@pytest.mark.parametrize("key", LEGACY_PACKS)
def test_pack_identity(key: str) -> None:
    pack = load(key)
    assert pack["key"] == key
    assert text(pack["name"])


@pytest.mark.parametrize("key", LEGACY_PACKS)
def test_departments_and_agents(key: str) -> None:
    pack = load(key)
    departments = pack.get("departments")
    assert isinstance(departments, list) and departments
    assert len(departments) >= 3, "%s has %d departments" % (key, len(departments))

    total_agents = 0
    for department in departments:
        assert text(department.get("key")), key
        assert text(department.get("name")), department["key"]
        agents = department.get("agents")
        assert isinstance(agents, list) and agents, department["key"]
        for agent in agents:
            total_agents += 1
            assert text(agent.get("name")), department["key"]
            assert text(agent.get("role")), agent["name"]
            skills = agent.get("skills")
            assert isinstance(skills, list) and skills, agent["name"]
            assert all(text(skill) for skill in skills), agent["name"]
            tools = agent.get("tools", [])
            assert isinstance(tools, list), agent["name"]
            assert all(text(tool) for tool in tools), agent["name"]
            if "id" in agent:
                assert text(agent["id"]), agent["name"]

    assert total_agents >= len(departments), key
