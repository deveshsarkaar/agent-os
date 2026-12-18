"""Keep the operator's demo checklist in sync with the pack catalogue."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKS_DIR = ROOT / "app" / "packs"
CHECKLIST = ROOT / "docs" / "QA_29_PACKS.md"


def test_checklist_lists_each_pack_once_with_the_correct_name_and_agent_count():
    expected = {}
    for path in PACKS_DIR.glob("*.json"):
        pack = json.loads(path.read_text(encoding="utf-8"))
        assert pack["key"] == path.stem, f"Pack key does not match filename: {path.name}"
        count = sum(len(department["agents"]) for department in pack["departments"])
        expected[path.stem] = (pack["name"], str(count))
    assert expected, "No pack JSON files found"

    table = [line for line in CHECKLIST.read_text(encoding="utf-8").splitlines() if line.startswith("|")]
    assert len(table) >= 2, "Checklist table is missing"
    columns = [cell.strip() for cell in table[0].strip("|").split("|")]
    assert columns == [
        "Pack key", "Display name", "Agent count", "Login works", "Pack switch works",
        "Agent panel opens (name, role, skills, tools)",
    ]

    listed = {}
    for line in table[2:]:
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        assert len(cells) == len(columns), f"Invalid checklist row: {line}"
        key, name, count, *checks = cells
        key = key.strip("`")
        assert key not in listed, f"Duplicate checklist row: {key}"
        assert checks == ["[ ]"] * 3, f"Expected three blank checks for {key}"
        listed[key] = (name, count)

    assert listed == expected
