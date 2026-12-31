"""Redaction, structured adapter events and the metrics hook."""
from __future__ import annotations

import json
import logging

import httpx
import pytest

from app.integrations.adapters import _observability
from app.integrations.adapters.base import Adapter, IntegrationError

TOKEN = "fake-live-token-0123456789"


class ProbeAdapter(Adapter):
    key = "probe"
    department = "lead_research"
    auth = ("PROBE_TOKEN",)
    base_url = "https://probe.invalid/v1"

    def tools(self):
        return [{"name": "probe_read", "description": "Read records.",
                 "input_schema": {"type": "object", "properties": {}}}]

    def _execute(self, action, params):
        token = self.secret("PROBE_TOKEN")
        if params.get("echo_token"):
            raise IntegrationError(f"probe: provider rejected {token}")
        response = self.call("GET", "/items")
        return self.result(action, None, self.json(response))


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    monkeypatch.setenv("PROBE_TOKEN", TOKEN)
    _observability.clear_registered_secrets()
    _observability.clear_recent_events()
    _observability.set_metrics_hook(None)
    yield
    _observability.set_metrics_hook(None)
    _observability.clear_registered_secrets()
    _observability.clear_recent_events()


@pytest.fixture
def http(monkeypatch):
    def handle(_transport, request):
        return httpx.Response(200, json={"id": "one"})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)


def events(caplog):
    records = [record.getMessage() for record in caplog.records
               if record.name == _observability.LOGGER_NAME]
    return [json.loads(message) for message in records]


def test_success_records_adapter_action_status_latency(http, caplog):
    with caplog.at_level(logging.INFO, logger=_observability.LOGGER_NAME):
        assert ProbeAdapter().execute("probe_read", {}).ok
    (event,) = events(caplog)
    assert event["adapter"] == "probe"
    assert event["action"] == "probe_read"
    assert event["status"] == "ok"
    assert isinstance(event["latency_ms"], (int, float)) and event["latency_ms"] >= 0
    assert event["attempts"] == 1
    assert "error" not in event


def test_failure_records_the_exception_class_only(monkeypatch, caplog):
    def handler(_transport, request):
        return httpx.Response(403, json={"detail": "nope"})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handler)
    with caplog.at_level(logging.INFO, logger=_observability.LOGGER_NAME):
        with pytest.raises(IntegrationError):
            ProbeAdapter().execute("probe_read", {})
    (event,) = events(caplog)
    assert event["status"] == "error"
    assert event["error"] == "IntegrationError"


def test_unconfigured_adapter_is_recorded_and_still_refused(monkeypatch, caplog):
    monkeypatch.delenv("PROBE_TOKEN", raising=False)
    with caplog.at_level(logging.INFO, logger=_observability.LOGGER_NAME):
        with pytest.raises(IntegrationError, match=r"^probe: not configured$"):
            ProbeAdapter().execute("probe_read", {})
    (event,) = events(caplog)
    assert event["status"] == "error" and event["error"] == "NotConfigured"


def test_a_credential_echoed_by_an_adapter_never_reaches_the_error_or_the_log(http, caplog):
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(IntegrationError) as raised:
            ProbeAdapter().execute("probe_read", {"echo_token": True})
    assert TOKEN not in str(raised.value)
    assert str(raised.value) == "probe: provider rejected [redacted]"
    assert raised.value.__cause__ is None
    assert TOKEN not in caplog.text


def test_a_credential_read_through_secret_is_registered(monkeypatch):
    adapter = ProbeAdapter()
    assert _observability.registered_secret_count() == 0
    adapter.secret("PROBE_TOKEN")
    assert _observability.redact_text(f"key={TOKEN}") == "key=[redacted]"


def test_logs_carry_no_url_body_or_response(http, caplog):
    with caplog.at_level(logging.DEBUG, logger=_observability.LOGGER_NAME):
        ProbeAdapter().execute("probe_read", {})
    assert "https://" not in caplog.text
    assert "probe.invalid" not in caplog.text
    assert "items" not in caplog.text


@pytest.mark.parametrize("text,expected", [
    ("key sk_live_abcdef123456 leaked", "key [redacted] leaked"),
    ("Authorization: Bearer abcdefghijklmnop", "Authorization: Bearer [redacted]"),
    ("https://x.invalid/v1?api_key=supersecret&q=1",
     "https://x.invalid/v1?api_key=[redacted]&q=1"),
    ("ghp_abcdefghijklmnopqrstuvwxyz0123", "[redacted]"),
    ("github_pat_11ABCDEFG0_abcdefghijklmnop", "[redacted]"),
    ("AKIAIOSFODNN7EXAMPLE", "[redacted]"),
    ("AIzaSyA1234567890abcdefghijklmnopqrs", "[redacted]"),
    ("xoxb-123456789012-abcdefghijkl", "[redacted]"),
])
def test_redact_text_masks_token_shapes(text, expected):
    assert _observability.redact_text(text) == expected


@pytest.mark.parametrize("text", [
    "probe: HTTP 503",
    "probe: request failed",
    "whatsapp_cloud: invalid configured phone ID",
])
def test_redact_text_leaves_ordinary_messages_alone(text):
    assert _observability.redact_text(text) == text


def test_short_values_are_not_registered():
    _observability.register_secret("abc")
    assert _observability.registered_secret_count() == 0
    assert _observability.redact_text("abc") == "abc"


def test_metrics_hook_receives_each_event(http):
    seen = []
    _observability.set_metrics_hook(seen.append)
    ProbeAdapter().execute("probe_read", {})
    assert len(seen) == 1
    assert seen[0]["adapter"] == "probe" and seen[0]["status"] == "ok"


def test_a_broken_metrics_hook_never_fails_the_call(http):
    def explode(_event):
        raise RuntimeError("sink down")

    _observability.set_metrics_hook(explode)
    assert ProbeAdapter().execute("probe_read", {}).ok


def test_recent_events_keep_the_newest_entries(http):
    for _ in range(3):
        ProbeAdapter().execute("probe_read", {})
    assert [event["status"] for event in _observability.recent_events(2)] == ["ok", "ok"]
    assert len(_observability.recent_events()) == 3


def test_recent_events_are_copies(http):
    ProbeAdapter().execute("probe_read", {})
    _observability.recent_events()[0]["status"] = "tampered"
    assert _observability.recent_events()[0]["status"] == "ok"


@pytest.mark.parametrize("name,is_secret", [
    ("WHATSAPP_TOKEN", True),
    ("STRIPE_SECRET_KEY", True),
    ("EXOTEL_API_KEY", True),
    ("EXOTEL_API_TOKEN", True),
    ("HUBSPOT_ACCESS_TOKEN", True),
    ("EXOTEL_REGION", False),
    ("WHATSAPP_PHONE_ID", False),
    ("GOOGLE_CALENDAR_ID", False),
    ("EXOTEL_ACCOUNT_SID", False),
])
def test_only_credential_variables_are_treated_as_secrets(name, is_secret):
    assert _observability.is_secret_name(name) is is_secret


def test_configuration_read_through_secret_is_never_masked(monkeypatch):
    """A region is configuration: masking it would corrupt a real error message."""
    monkeypatch.setenv("EXOTEL_REGION", "singapore")
    _observability.register_env_secrets(("EXOTEL_REGION",))

    class RegionAdapter(ProbeAdapter):
        auth = ("EXOTEL_REGION",)

        def _execute(self, action, params):
            raise IntegrationError(
                f"probe: EXOTEL_REGION must be singapore or mumbai, not {self.secret('EXOTEL_REGION')}"
            )

    with pytest.raises(IntegrationError, match="must be singapore or mumbai"):
        RegionAdapter().execute("probe_read", {})
    assert _observability.redact_text("must be singapore or mumbai") == (
        "must be singapore or mumbai"
    )
