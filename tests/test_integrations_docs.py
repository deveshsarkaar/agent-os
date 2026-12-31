"""docs/INTEGRATIONS.md must describe every adapter that actually exists.

The document is the operator's guide, so drift is a real failure: a connector
whose credential moved, a tool that was renamed, or an adapter that shipped
without a section all send someone to the wrong place at the worst time. These
tests read the code and the document and compare them.
"""

import re
from pathlib import Path

import pytest

from app.integrations.adapters import ALL_ADAPTERS
from app.integrations.adapters import manifest as manifests
from app.integrations.catalog import DEPARTMENTS
from app.integrations.webhook_security import PROVIDERS as WEBHOOK_PROVIDERS
from app.integrations.webhook_security import _SECRET_ENV

DOC = Path(__file__).resolve().parent.parent / "docs" / "INTEGRATIONS.md"
TEXT = DOC.read_text(encoding="utf-8")

HEADING = re.compile(r"\n### `([a-z0-9_]+)` - ")

SHARED_ENV = (
    "ADAPTER_HTTP_TIMEOUT_SECONDS",
    "ADAPTER_RETRY_MAX_ATTEMPTS",
    "ADAPTER_RETRY_BASE_SECONDS",
    "ADAPTER_RETRY_MAX_SECONDS",
    "ADAPTER_RETRY_AFTER_MAX_SECONDS",
)


def sections():
    """``{adapter key: section text}`` for every ``### `key` - Name`` block."""
    parts = HEADING.split(TEXT)
    assert parts[0], "the document should start with prose before the first connector"
    return {parts[index]: parts[index + 1] for index in range(1, len(parts) - 1, 2)}


def test_the_document_exists_and_is_not_a_stub():
    assert DOC.is_file()
    assert len(TEXT) > 20_000, "the guide should cover every connector in detail"


def test_every_adapter_has_its_own_section():
    documented = set(sections())
    expected = {adapter.key for adapter in ALL_ADAPTERS}
    assert expected - documented == set(), "adapters with no section"
    assert documented - expected == set(), "sections for adapters that do not exist"


def test_every_section_names_the_credentials_base_url_and_verification():
    blocks = sections()
    for adapter in ALL_ADAPTERS:
        block = blocks[adapter.key]
        for name in adapter.auth:
            assert f"`{name}`" in block, (adapter.key, name)
        assert adapter.base_url in block, adapter.key
        assert "**Where to get it.**" in block, adapter.key
        assert "**Verify.**" in block, adapter.key


def test_every_tool_is_documented_with_its_approval_class():
    blocks = sections()
    for adapter in ALL_ADAPTERS:
        block = blocks[adapter.key]
        declared = manifests._DECLARED.get(adapter.key, {}).get("tools", {})
        for tool in adapter.tools():
            assert f"`{tool['name']}`" in block, (adapter.key, tool["name"])
            klass = declared.get(tool["name"])
            if klass:
                row = next(
                    line for line in block.splitlines()
                    if line.startswith(f"| `{tool['name']}` |")
                )
                assert f"| {klass} |" in row, (adapter.key, tool["name"])


def test_every_department_has_a_section():
    assert len(DEPARTMENTS) == 5
    headings = re.findall(r"\n## (.+)\n", TEXT)
    for title in ("Calling", "Content", "Lead research", "Outreach", "Sales / CRM"):
        assert title in headings, title


def test_approval_classes_and_shared_environment_are_explained():
    for word in ("`read`", "`write`", "`paid`"):
        assert word in TEXT
    for name in SHARED_ENV:
        assert f"`{name}`" in TEXT


def test_webhook_secrets_are_documented():
    for provider in WEBHOOK_PROVIDERS:
        assert f"`{provider}`" in TEXT
        assert f"`{_SECRET_ENV[provider]}`" in TEXT


def test_manifest_gaps_are_called_out_rather_than_hidden():
    # Three adapters have no complete manifest declaration on this base. The
    # guide must say so instead of presenting them as classified.
    blocks = sections()
    for adapter in ALL_ADAPTERS:
        declared = manifests._DECLARED.get(adapter.key)
        if not declared:
            assert "**Manifest gap.**" in blocks[adapter.key], adapter.key


def test_verification_steps_are_actionable():
    for needle in (
        "/api/integrations/manifests",
        "/api/integrations",
        "scripts/check_",
        "NotConfigured",
        "Retry-After",
        "WebhookRejected",
    ):
        assert needle in TEXT, needle


@pytest.mark.parametrize("adapter", ALL_ADAPTERS, ids=[a.key for a in ALL_ADAPTERS])
def test_a_section_does_not_leak_placeholder_secrets(adapter):
    # A guide can name a variable; it must never show a value for one.
    block = sections()[adapter.key]
    assert "sk-" not in block
    assert not re.search(r"(API_KEY|TOKEN|SECRET)\s*=\s*[A-Za-z0-9]{12,}", block)
