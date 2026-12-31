"""Retries, backoff and idempotency on the shared adapter transport."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from types import SimpleNamespace

import httpx
import pytest

from app.integrations.adapters import base as base_module
from app.integrations.adapters import _resilience
from app.integrations.adapters import ALL_ADAPTERS
from app.integrations.adapters.base import Adapter, IntegrationError


class ProbeAdapter(Adapter):
    """Two tools: one safe to repeat, one a side effect."""

    key = "probe"
    department = "lead_research"
    auth = ("PROBE_TOKEN",)
    base_url = "https://probe.invalid/v1"

    def tools(self):
        return [
            {"name": "probe_read", "description": "Read records.",
             "input_schema": {"type": "object", "properties": {}}},
            {"name": "probe_write", "description": "Send something once.",
             "input_schema": {
                 "type": "object",
                 "properties": {"idempotency_key": {"type": "string"}},
             }},
        ]

    def _execute(self, action, params):
        if action == "probe_read":
            response = self.call("GET", "/items")
        else:
            response = self.call("POST", "/items", json={"a": 1},
                                 idempotency_key=params.get("idempotency_key"))
        return self.result(action, None, self.json(response))


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    monkeypatch.setenv("PROBE_TOKEN", "fake-probe-token")
    for name in (
        "ADAPTER_RETRY_MAX_ATTEMPTS", "ADAPTER_RETRY_BASE_SECONDS",
        "ADAPTER_RETRY_MAX_SECONDS", "ADAPTER_RETRY_AFTER_MAX_SECONDS",
        "ADAPTER_HTTP_TIMEOUT_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)
    _resilience.record_attempts(1)


@pytest.fixture
def http(monkeypatch):
    """Queue of replies plus the sleeps the retry loop asked for."""
    state = SimpleNamespace(requests=[], replies=[], sleeps=[])

    def handle(_transport, request):
        state.requests.append(request)
        reply = state.replies.pop(0) if state.replies else httpx.Response(200, json={"ok": True})
        return reply(request) if callable(reply) else reply

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setattr(base_module, "sleep", state.sleeps.append)
    return state


def test_read_retries_a_busy_provider_then_succeeds(http):
    http.replies = [httpx.Response(503), httpx.Response(200, json={"id": "one"})]
    result = ProbeAdapter().execute("probe_read", {})
    assert result.ok and result.raw == {"id": "one"}
    assert len(http.requests) == 2
    assert _resilience.attempts_used() == 2
    assert len(http.sleeps) == 1 and http.sleeps[0] > 0


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_every_transient_status_is_retryable_for_a_read(http, status):
    http.replies = [httpx.Response(status), httpx.Response(200, json={})]
    assert ProbeAdapter().execute("probe_read", {}).ok
    assert len(http.requests) == 2


@pytest.mark.parametrize("status", [301, 400, 401, 403, 404, 422])
def test_permanent_statuses_are_returned_after_one_attempt(http, status):
    http.replies = [httpx.Response(status), httpx.Response(200, json={})]
    with pytest.raises(IntegrationError, match=rf"^probe: HTTP {status}$"):
        ProbeAdapter().execute("probe_read", {})
    assert len(http.requests) == 1


def test_read_stops_after_the_attempt_budget(http):
    http.replies = [httpx.Response(503)] * 3
    with pytest.raises(IntegrationError, match=r"^probe: HTTP 503$"):
        ProbeAdapter().execute("probe_read", {})
    assert len(http.requests) == 3


def test_side_effect_without_idempotency_key_is_attempted_once(http):
    http.replies = [httpx.Response(503), httpx.Response(200, json={})]
    with pytest.raises(IntegrationError, match=r"^probe: HTTP 503$"):
        ProbeAdapter().execute("probe_write", {})
    assert len(http.requests) == 1


def test_side_effect_with_idempotency_key_retries_with_the_same_key(http):
    http.replies = [httpx.Response(429), httpx.Response(200, json={})]
    assert ProbeAdapter().execute("probe_write", {"idempotency_key": "order-42"}).ok
    assert len(http.requests) == 2
    assert [request.headers["Idempotency-Key"] for request in http.requests] == ["order-42"] * 2
    assert [request.content for request in http.requests] == [b'{"a":1}'] * 2


def test_caller_supplied_idempotency_header_makes_a_post_retryable(http):
    http.replies = [httpx.Response(502), httpx.Response(200, json={})]
    ProbeAdapter().call("POST", "/items", headers={"Idempotency-Key": "caller-key"}, json={})
    assert len(http.requests) == 2


@pytest.mark.parametrize("key", ["", "has space\nand newline", "x" * 256, 7])
def test_invalid_idempotency_key_is_rejected_before_transport(http, key):
    with pytest.raises(IntegrationError, match=r"^probe: invalid idempotency key$"):
        ProbeAdapter().call("POST", "/items", json={}, idempotency_key=key)
    assert http.requests == []


def test_retry_after_seconds_is_honoured(http):
    http.replies = [httpx.Response(429, headers={"Retry-After": "7"}),
                    httpx.Response(200, json={})]
    assert ProbeAdapter().execute("probe_read", {}).ok
    assert http.sleeps == [7.0]


def test_retry_after_http_date_is_honoured(http):
    when = datetime.now(timezone.utc) + timedelta(seconds=3)
    http.replies = [httpx.Response(503, headers={"Retry-After": format_datetime(when, usegmt=True)}),
                    httpx.Response(200, json={})]
    assert ProbeAdapter().execute("probe_read", {}).ok
    assert 0 < http.sleeps[0] <= 3.5


def test_retry_after_is_clamped_to_the_configured_maximum(http):
    http.replies = [httpx.Response(429, headers={"Retry-After": "9999"}),
                    httpx.Response(200, json={})]
    assert ProbeAdapter().execute("probe_read", {}).ok
    assert http.sleeps == [_resilience.DEFAULT_MAX_RETRY_AFTER]


def test_unreadable_retry_after_falls_back_to_backoff(http):
    http.replies = [httpx.Response(429, headers={"Retry-After": "soon"}),
                    httpx.Response(200, json={})]
    assert ProbeAdapter().execute("probe_read", {}).ok
    assert 0 < http.sleeps[0] <= _resilience.DEFAULT_MAX_DELAY * 1.25


def test_transport_failure_is_retried_for_a_read(http):
    def unreachable(request):
        raise httpx.ConnectError("no route", request=request)

    http.replies = [unreachable, unreachable, unreachable]
    with pytest.raises(IntegrationError, match=r"^probe: request failed$") as raised:
        ProbeAdapter().execute("probe_read", {})
    assert raised.value.__cause__ is None
    assert len(http.requests) == 3


def test_transport_failure_is_not_retried_for_a_side_effect(http):
    def unreachable(request):
        raise httpx.ReadTimeout("slow", request=request)

    http.replies = [unreachable, httpx.Response(200, json={})]
    with pytest.raises(IntegrationError, match=r"^probe: request failed$"):
        ProbeAdapter().execute("probe_write", {})
    assert len(http.requests) == 1


def test_attempt_budget_comes_from_the_environment(http, monkeypatch):
    monkeypatch.setenv("ADAPTER_RETRY_MAX_ATTEMPTS", "2")
    http.replies = [httpx.Response(503)] * 3
    with pytest.raises(IntegrationError, match=r"^probe: HTTP 503$"):
        ProbeAdapter().execute("probe_read", {})
    assert len(http.requests) == 2


@pytest.mark.parametrize("value", ["0", "-3", "99", "lots", "nan"])
def test_invalid_attempt_budget_falls_back_to_the_default(http, monkeypatch, value):
    monkeypatch.setenv("ADAPTER_RETRY_MAX_ATTEMPTS", value)
    http.replies = [httpx.Response(503)] * 4
    with pytest.raises(IntegrationError, match=r"^probe: HTTP 503$"):
        ProbeAdapter().execute("probe_read", {})
    assert len(http.requests) == _resilience.DEFAULT_MAX_ATTEMPTS


def test_backoff_doubles_and_stops_at_the_cap():
    policy = _resilience.RetryPolicy(base_delay=1.0, max_delay=5.0)
    no_jitter = lambda _low, _high: 0.0  # noqa: E731
    assert [ _resilience.backoff_delay(attempt, policy, rand=no_jitter) for attempt in (1, 2, 3, 9) ] == [
        1.0, 2.0, 4.0, 5.0,
    ]


def test_timeout_comes_from_the_environment(http, monkeypatch):
    monkeypatch.setenv("ADAPTER_HTTP_TIMEOUT_SECONDS", "5")
    assert ProbeAdapter().execute("probe_read", {}).ok
    assert http.requests[0].extensions["timeout"] == dict.fromkeys(
        ("connect", "read", "write", "pool"), 5.0
    )


@pytest.mark.parametrize("value", ["0", "600", "slow"])
def test_invalid_timeout_falls_back_to_the_default(http, monkeypatch, value):
    monkeypatch.setenv("ADAPTER_HTTP_TIMEOUT_SECONDS", value)
    assert ProbeAdapter().execute("probe_read", {}).ok
    assert http.requests[0].extensions["timeout"] == dict.fromkeys(
        ("connect", "read", "write", "pool"), ProbeAdapter.DEFAULT_TIMEOUT_SECONDS
    )


def test_attempt_count_resets_between_calls(http):
    http.replies = [httpx.Response(503), httpx.Response(200, json={})]
    ProbeAdapter().execute("probe_read", {})
    assert _resilience.attempts_used() == 2
    ProbeAdapter().execute("probe_read", {})
    assert _resilience.attempts_used() == 1


def test_no_adapter_shadows_the_shared_transport_hooks():
    """A provider method with the same name would silently replace the transport."""
    for adapter in ALL_ADAPTERS:
        for name in ("_round_trip", "_request_factory", "_idempotency_value"):
            assert name not in type(adapter).__dict__, f"{adapter.key} shadows {name}"
