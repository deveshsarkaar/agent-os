"""Pack-specific contract for Real Estate."""
from pathlib import Path

from app.packs import load_pack


def test_real_estate_pack_contract():
    key = Path(__file__).stem.removeprefix("test_pack_")
    pack = load_pack("real_estate")

    assert pack["key"] == key
    assert {department["key"] for department in pack["departments"]} == {
        "leads", "calling", "followup", "crm", "outreach", "content",
    }
    for department in pack["departments"]:
        assert department["agents"], department["key"]
        for agent in department["agents"]:
            assert isinstance(agent["role"], str) and agent["role"].strip(), department["key"]
            assert isinstance(agent["skills"], list) and agent["skills"], agent["name"]
            assert all(isinstance(skill, str) and skill.strip() for skill in agent["skills"]), agent["name"]
