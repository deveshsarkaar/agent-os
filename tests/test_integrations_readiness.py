"""docs/REAL_ESTATE_READINESS.md must describe the registry that exists today.

The readiness table is the operator's answer to "what is missing before this
connector can be called live", so it has to move with the code: an adapter with
no row, a row for an adapter that does not exist, a variable name the adapter
does not declare, or a leaked value all send someone to the wrong place.
"""

import re
from pathlib import Path

from app.integrations.adapters import ALL_ADAPTERS

DOC = Path(__file__).resolve().parent.parent / "docs" / "REAL_ESTATE_READINESS.md"
TEXT = DOC.read_text(encoding="utf-8")
ROW = re.compile(r"^\| `([a-z0-9_]+)` \| ([a-z_]+) \| (yes|no) \| ([a-z\- ]+) \| (.+) \|$", re.M)


def rows() -> dict[str, re.Match]:
    return {match.group(1): match for match in ROW.finditer(TEXT)}


def test_the_document_exists_and_explains_itself():
    assert DOC.is_file()
    assert "## How to read this" in TEXT
    assert "configured" in TEXT and "write-gated" in TEXT
    assert "CHECK_ALLOW_WRITE=1" in TEXT


def test_every_adapter_has_exactly_one_row():
    documented = set(rows())
    expected = {adapter.key for adapter in ALL_ADAPTERS}
    assert expected - documented == set(), "adapters with no row"
    assert documented - expected == set(), "rows for adapters that do not exist"


def test_a_row_names_the_department_and_the_smoke_mode():
    for adapter in ALL_ADAPTERS:
        row = rows()[adapter.key]
        assert row.group(2) == adapter.department, adapter.key
        assert row.group(4) in {"read-only call", "local parse", "write-gated"}, adapter.key


def test_a_row_only_names_variables_the_adapter_declares():
    for adapter in ALL_ADAPTERS:
        listed = set(re.findall(r"`([A-Z][A-Z0-9_]*)`", rows()[adapter.key].group(5)))
        assert listed <= set(adapter.auth), adapter.key


def test_the_journey_section_names_every_step():
    for step in (
        "Lead intake from a portal",
        "Call the lead",
        "Book the site visit",
        "CRM write-back",
        "Booking token and e-sign",
        "Reviews and listings",
    ):
        assert f"| {step} |" in TEXT, step


def test_the_document_never_carries_a_value():
    assert "sk-" not in TEXT
    assert not re.search(r"[A-Z][A-Z0-9_]{4,}\s*=\s*[A-Za-z0-9]{8,}", TEXT)
    assert not re.search(r"Bearer [A-Za-z0-9]{8,}", TEXT)
