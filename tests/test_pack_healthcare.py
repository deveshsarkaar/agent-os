"""Pack-specific contract for Healthcare."""
from pathlib import Path

from app.packs import load_pack


def test_healthcare_pack_contract():
    key = Path(__file__).stem.removeprefix("test_pack_")
    pack = load_pack("healthcare")

    assert pack["key"] == key
    assert len(pack["departments"]) == 3
    for department in pack["departments"]:
        assert department["agents"], department["key"]
        for agent in department["agents"]:
            assert isinstance(agent["role"], str) and agent["role"].strip(), department["key"]
            assert isinstance(agent["skills"], list) and agent["skills"], agent["name"]
            assert all(isinstance(skill, str) and skill.strip() for skill in agent["skills"]), agent["name"]
