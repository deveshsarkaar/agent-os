"""Adapter manifests: schema conformance, adapter agreement and the HTTP surface."""
from __future__ import annotations

import copy
import json

import pytest

from app.integrations.adapters import ALL_ADAPTERS, get_adapter
from app.integrations.adapters.base import Adapter
from app.integrations.adapters.manifest import (
    APPROVAL_CLASSES,
    AUTH_KINDS,
    MANIFEST_SCHEMA,
    SCHEMA_VERSION,
    adapter_manifest,
    all_manifests,
    build_manifest,
    highest_approval_class,
    validate_manifest,
)

# Metered calls, SMS, WhatsApp templates, e-signing runs and avatar videos are
# the only tools allowed to spend money, so a downgrade has to be deliberate.
_PAID_TOOLS = {
    "twilio_voice_create_call",
    "twilio_sms_send_message",
    "exotel_connect_call",
    "vapi_create_call",
    "retell_create_phone_call",
    "plivo_create_call",
    "knowlarity_make_call",
    "whatsapp_cloud_send_template",
    "whatsapp_cloud_send_visit_message",
    "wabridge_send_visit_message",
    "razorpay_create_payment_link",
    "stripe_create_payment_link",
    "heygen_create_avatar_video",
    "msg91_send_flow_sms",
    "leegality_create_sign_request",    "cashfree_create_payment_link",
    "payu_create_payment_link",
    "interakt_send_template", "gupshup_send_template",
    "digio_create_esign_request",

}


@pytest.mark.parametrize("adapter", ALL_ADAPTERS, ids=lambda adapter: adapter.key)
def test_every_adapter_publishes_a_valid_manifest(adapter):
    manifest = build_manifest(adapter)
    assert validate_manifest(manifest) == []
    assert manifest["schema_version"] == SCHEMA_VERSION
    assert manifest["key"] == adapter.key
    assert manifest["department"] == adapter.department
    assert manifest["base_url"] == adapter.base_url
    assert manifest["auth"]["env"] == list(adapter.auth)
    assert manifest["auth"]["kind"] in AUTH_KINDS
    assert isinstance(manifest["auth"]["scopes"], list)


@pytest.mark.parametrize("adapter", ALL_ADAPTERS, ids=lambda adapter: adapter.key)
def test_manifest_tools_are_the_adapter_tools(adapter):
    manifest = build_manifest(adapter)
    published = {tool["name"]: tool for tool in adapter.tools()}
    listed = {tool["name"]: tool for tool in manifest["tools"]}
    assert set(listed) == set(published)
    for name, tool in published.items():
        assert listed[name]["description"] == tool["description"]
        assert listed[name]["input_schema"] == tool["input_schema"]
        assert listed[name]["approval_class"] in APPROVAL_CLASSES
    assert manifest["approval_class"] == highest_approval_class(
        [tool["approval_class"] for tool in manifest["tools"]]
    )


def test_manifests_are_stable_json():
    manifests = all_manifests()
    assert len(manifests) == len(ALL_ADAPTERS)
    encoded = json.dumps(manifests, allow_nan=False)
    assert json.loads(encoded) == manifests
    assert encoded == json.dumps(all_manifests(), allow_nan=False)


def test_manifest_publishes_credential_names_not_values(monkeypatch):
    for adapter in ALL_ADAPTERS:
        for env in adapter.auth:
            monkeypatch.setenv(env, f"secret-value-{adapter.key}")
    encoded = json.dumps(all_manifests(), allow_nan=False)
    assert "secret-value-" not in encoded
    for adapter in ALL_ADAPTERS:
        assert adapter.key not in json.dumps(adapter.auth)
        for env in adapter.auth:
            assert env in encoded


def test_paid_tools_are_only_the_metered_ones():
    paid = {
        tool["name"]
        for manifest in all_manifests()
        for tool in manifest["tools"]
        if tool["approval_class"] == "paid"
    }
    assert paid == _PAID_TOOLS


def test_read_only_adapters_never_ask_for_approval_beyond_read():
    for manifest in all_manifests():
        classes = {tool["approval_class"] for tool in manifest["tools"]}
        if manifest["approval_class"] == "read":
            assert classes == {"read"}


def test_ads_and_lead_ad_adapters_publish_their_declared_classes():
    # Regression: the ads and lead-ad adapters were registered after the
    # declaration table, so the manifest refused to build for them at all.
    assert adapter_manifest("serper")["approval_class"] == "read"
    # A leadgen delivery now creates a lead, so the adapter's highest class is write.
    assert adapter_manifest("meta_lead_ads")["approval_class"] == "write"
    assert adapter_manifest("google_ads")["approval_class"] == "write"
    assert {
        tool["name"]: tool["approval_class"]
        for tool in adapter_manifest("google_ads")["tools"]
    } == {
        "google_ads_ingest_lead_form": "write",
        "google_ads_ingest_lead_conversion": "write",
    }


def test_manifest_lookup_by_exact_key():
    assert adapter_manifest("telegram")["key"] == "telegram"
    assert adapter_manifest("TELEGRAM") is None
    assert adapter_manifest("unsupported_provider") is None
    assert get_adapter("telegram").key == "telegram"


def test_undeclared_adapter_is_refused():
    class UndeclaredAdapter(Adapter):
        key = "undeclared_provider"
        department = "sales"
        auth = ("UNDECLARED_TOKEN",)
        base_url = "https://example.invalid"

        def tools(self):
            return []

    with pytest.raises(KeyError, match="undeclared_provider"):
        build_manifest(UndeclaredAdapter())


def test_declared_tools_must_match_the_adapter():
    class DriftedAdapter(Adapter):
        key = "telegram"
        department = "outreach"
        auth = ("TELEGRAM_BOT_TOKEN",)
        base_url = "https://api.telegram.org"

        def tools(self):
            return [{
                "name": "telegram_send_message",
                "description": "Send one message.",
                "input_schema": {"type": "object", "properties": {}},
            }, {
                "name": "telegram_send_photo",
                "description": "Send one photo.",
                "input_schema": {"type": "object", "properties": {}},
            }]

    with pytest.raises(ValueError, match="declared tools do not match"):
        build_manifest(DriftedAdapter())


def test_highest_approval_class_orders_read_write_paid():
    assert highest_approval_class(["read"]) == "read"
    assert highest_approval_class(["read", "write"]) == "write"
    assert highest_approval_class(["write", "paid", "read"]) == "paid"
    with pytest.raises(ValueError, match="at least one tool"):
        highest_approval_class([])
    with pytest.raises(ValueError, match="unknown approval class"):
        highest_approval_class(["free"])


def _telegram_manifest():
    return build_manifest(get_adapter("telegram"))


@pytest.mark.parametrize(
    "mutate, expected",
    [
        (lambda m: m.pop("tools"), "missing required field 'tools'"),
        (lambda m: m.update(key="Telegram"), "does not match ^[a-z]"),
        (lambda m: m.update(approval_class="free"), "is not one of"),
        (lambda m: m.update(unexpected="value"), "unexpected field 'unexpected'"),
        (lambda m: m["auth"].update(env=[]), "fewer than 1 item"),
        (lambda m: m["auth"].update(env=["lower_case"]), "does not match"),
        (lambda m: m["auth"].update(kind="magic"), "is not one of"),
        (lambda m: m.update(base_url="http://api.telegram.org"), "does not match ^https"),
        (lambda m: m.update(department="finance"), "is not one of"),
        (lambda m: m["tools"][0].update(input_schema={}), "missing required field 'type'"),
        (lambda m: m["tools"][0].update(approval_class="cheap"), "is not one of"),
        (lambda m: m["tools"][0].pop("description"), "missing required field 'description'"),
        (lambda m: m.update(schema_version="2.0"), "is not one of"),
        (lambda m: m["tools"].append(dict(m["tools"][0])), None),
    ],
)
def test_validate_manifest_reports_problems(mutate, expected):
    manifest = copy.deepcopy(_telegram_manifest())
    mutate(manifest)
    problems = validate_manifest(manifest)
    if expected is None:
        assert problems == []
    else:
        assert any(expected in problem for problem in problems), problems


def test_valid_manifest_passes_and_schema_is_published():
    assert validate_manifest(_telegram_manifest()) == []
    assert MANIFEST_SCHEMA["title"] == "Agent OS integration adapter manifest"
    assert MANIFEST_SCHEMA["properties"]["auth"]["properties"]["kind"]["enum"] == list(AUTH_KINDS)


def test_manifests_endpoint_lists_every_adapter(client):
    body = client.get("/api/integrations/manifests").json()
    assert body["count"] == len(ALL_ADAPTERS)
    assert len(body["manifests"]) == len(ALL_ADAPTERS)
    keys = [manifest["key"] for manifest in body["manifests"]]
    assert keys == [adapter.key for adapter in ALL_ADAPTERS]
    assert all(validate_manifest(manifest) == [] for manifest in body["manifests"])


def test_manifest_endpoint_returns_one_manifest(client):
    body = client.get("/api/integrations/manifests/telegram").json()
    manifest = body["manifest"]
    assert manifest["key"] == "telegram"
    assert manifest["auth"] == {
        "kind": "api_key",
        "env": ["TELEGRAM_BOT_TOKEN"],
        "scopes": [],
    }
    assert manifest["approval_class"] == "write"


def test_manifest_endpoint_rejects_unknown_key(client):
    response = client.get("/api/integrations/manifests/unsupported_provider")
    assert response.status_code == 404
    assert response.json()["detail"] == "unknown integration"
