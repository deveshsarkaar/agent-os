"""Check the stored shape and identity uniqueness of every industry pack."""
import json
from pathlib import Path

import pytest

PACK_DIR = Path(__file__).resolve().parents[1] / "app" / "packs"
PACK_FILES = sorted(PACK_DIR.glob("*.json"))
REQUIRED_TEXT = ("key", "name", "currency", "timezone")

# The core loader already identifies departments by key and agents by name/role
# when legacy packs omit explicit IDs. Do not allow new packs to omit them.
LEGACY_DEPARTMENT_KEYS = {"car_dealer", "clinic", "coaching", "healthcare", "marketing_agency", "real_estate"}
LEGACY_AGENT_NAMES = {"car_dealer", "healthcare", "marketing_agency", "real_estate"}


def nonempty_text(value):
    return isinstance(value, str) and bool(value.strip())


def test_pack_inventory_is_not_empty():
    assert PACK_FILES


@pytest.mark.parametrize("path", PACK_FILES, ids=lambda path: path.stem)
def test_pack_schema_and_identity(path):
    pack = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(pack, dict)
    assert all(nonempty_text(pack.get(field)) for field in REQUIRED_TEXT)
    assert pack["key"] == path.stem
    departments = pack.get("departments")
    assert isinstance(departments, list) and departments
    department_ids = set()
    agent_ids = set()
    for department in departments:
        assert isinstance(department, dict)
        department_id = department.get("id")
        if "id" not in department and path.stem in LEGACY_DEPARTMENT_KEYS:
            department_id = department.get("key")
        assert nonempty_text(department_id), department
        assert department_id not in department_ids, f"duplicate department ID: {department_id}"
        department_ids.add(department_id)
        agents = department.get("agents")
        assert isinstance(agents, list) and agents, department_id
        for agent in agents:
            assert isinstance(agent, dict), department_id
            if "id" not in agent and path.stem in LEGACY_AGENT_NAMES:
                agent_id = (agent.get("name"), agent.get("role"))
                assert all(nonempty_text(part) for part in agent_id), (department_id, agent)
            else:
                agent_id = agent.get("id")
                assert nonempty_text(agent_id), (department_id, agent)
            assert agent_id not in agent_ids, f"duplicate agent ID across departments: {agent_id}"
            agent_ids.add(agent_id)
