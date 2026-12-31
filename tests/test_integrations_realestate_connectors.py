"""docs/REAL_ESTATE_CONNECTORS.md must describe every adapter that actually exists.

That document is the real-estate runbook: which environment variables a connector reads, where
its keys come from, the command that proves it, and what it does in the lead-to-booking flow. A
connector that ships without a section, or a credential that is renamed without the document
following, sends someone to the wrong place at the worst time, so these tests read the code and
the document and compare them.
"""

import re
from pathlib import Path

import pytest

from app.integrations.adapters import ALL_ADAPTERS

DOC = Path(__file__).resolve().parent.parent / "docs" / "REAL_ESTATE_CONNECTORS.md"
TEXT = DOC.read_text(encoding="utf-8")

HEADING = re.compile(r"\n### `([a-z0-9_]+)` - ")


def sections() -> dict[str, str]:
    """``{adapter key: section text}`` for every ``### `key` - Name`` block."""
    parts = HEADING.split(TEXT)
    assert parts[0], "the document should start with prose before the first connector"
    return {parts[index]: parts[index + 1] for index in range(1, len(parts) - 1, 2)}


def test_the_document_exists_and_is_not_a_stub():
    assert DOC.is_file()
    assert len(TEXT) > 15_000, "the runbook should cover every connector in detail"


def test_every_adapter_has_its_own_section():
    documented = set(sections())
    expected = {adapter.key for adapter in ALL_ADAPTERS}
    assert expected - documented == set(), "adapters with no section"
    assert documented - expected == set(), "sections for adapters that do not exist"


@pytest.mark.parametrize("adapter", ALL_ADAPTERS, ids=[a.key for a in ALL_ADAPTERS])
def test_every_section_names_its_credentials_check_and_use(adapter):
    block = sections()[adapter.key]
    for name in adapter.auth:
        assert f"`{name}`" in block, (adapter.key, name)
    assert adapter.base_url in block, adapter.key
    assert f"`python scripts/check_{adapter.key}.py`" in block, adapter.key
    assert "**Where the keys come from.**" in block, adapter.key
    assert "**Real-estate use.**" in block, adapter.key


@pytest.mark.parametrize("adapter", ALL_ADAPTERS, ids=[a.key for a in ALL_ADAPTERS])
def test_every_tool_is_listed_in_its_section(adapter):
    block = sections()[adapter.key]
    for tool in adapter.tools():
        assert f"`{tool['name']}`" in block, (adapter.key, tool["name"])


@pytest.mark.parametrize("adapter", ALL_ADAPTERS, ids=[a.key for a in ALL_ADAPTERS])
def test_a_section_does_not_leak_placeholder_secrets(adapter):
    # A runbook can name a variable; it must never show a value for one.
    block = sections()[adapter.key]
    assert "sk-" not in block
    assert not re.search(r"(API_KEY|TOKEN|SECRET)\s*=\s*[A-Za-z0-9]{12,}", block)


def test_the_check_commands_the_document_names_actually_exist():
    scripts = Path(__file__).resolve().parent.parent / "scripts"
    for adapter in ALL_ADAPTERS:
        assert (scripts / f"check_{adapter.key}.py").is_file(), adapter.key


def test_the_document_says_where_the_live_answer_comes_from():
    # A reader must be pointed at the run that shows which keys are missing, not at a stale list.
    assert "python scripts/check_all.py" in TEXT
    assert "SKIP <key>: missing <VARS>" in TEXT
