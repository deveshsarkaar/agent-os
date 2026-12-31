"""The shared transport contract, applied to every registered adapter.

Retries, backoff and Retry-After already have focused tests. These are the
tickets that must hold for the whole fleet rather than for one adapter: one
timeout, one tenant quota, and one idempotency path.

Operators tune the three seams with environment variables, all read per call:
``ADAPTER_HTTP_TIMEOUT_SECONDS``, ``ADAPTER_QUOTA_REQUESTS`` /
``ADAPTER_QUOTA_WINDOW_SECONDS`` / ``ADAPTER_QUOTA_ENABLED``, and
``ADAPTER_RETRY_*`` for the retry budget.
"""
from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from app.integrations.adapters import ALL_ADAPTERS
from app.integrations.adapters import _quota
from app.integrations.adapters import base as base_module
from app.integrations.adapters.base import Adapter, IntegrationError, RateLimited

ADAPTER_IDS = [adapter.key for adapter in ALL_ADAPTERS]

QUOTA_ENV = (
    "ADAPTER_QUOTA_ENABLED",
    "ADAPTER_QUOTA_WINDOW_SECONDS",
    "ADAPTER_QUOTA_REQUESTS",
)


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    for name in QUOTA_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ADAPTER_RETRY_BASE_SECONDS", "0")
    _quota.reset()
    yield
    _quota.reset()


@pytest.fixture
def http(monkeypatch):
    """Transport seam: queued replies, the requests that reached it, no sleeping."""
    state = SimpleNamespace(requests=[], replies=[])

    def handle(_transport, request):
        state.requests.append(request)
        reply = state.replies.pop(0) if state.replies else httpx.Response(200, json={})
        return reply(request) if callable(reply) else reply

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setattr(base_module, "sleep", lambda _seconds: None)
    return state


@pytest.fixture
def configured(monkeypatch):
    """Every adapter is configured; nothing here tests credential presence."""
    for adapter in ALL_ADAPTERS:
        for env in adapter.auth:
            monkeypatch.setenv(env, "fake-value")


class KeyedAdapter(Adapter):
    """One tool that declares an idempotency key and one that does not."""

    key = "keyed"
    department = "lead_research"
    auth = ("KEYED_TOKEN",)
    base_url = "https://keyed.invalid/v1"

    def tools(self):
        return [
            {
                "name": "keyed_write",
                "description": "Send once, deduplicated by the provider.",
                "input_schema": {
                    "type": "object",
                    "properties": {"idempotency_key": {"type": "string"}},
                },
            },
            {
                "name": "keyed_plain",
                "description": "Send once, with no provider deduplication.",
                "input_schema": {"type": "object", "properties": {}},
            },
        ]

    def _execute(self, action, params):
        response = self.call("POST", "/items", json={"action": action})
        return self.result(action, None, self.json(response))


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_quota_admits_the_configured_number_then_refuses(monkeypatch):
    monkeypatch.setenv("ADAPTER_QUOTA_REQUESTS", "3")
    quota = _quota.Quota(clock=FakeClock())
    assert [quota.check("probe").allowed for _ in range(3)] == [True] * 3
    refused = quota.check("probe")
    assert not refused.allowed and 0 < refused.retry_after <= _quota.DEFAULT_WINDOW_SECONDS


def test_quota_window_frees_the_allowance_again(monkeypatch):
    monkeypatch.setenv("ADAPTER_QUOTA_REQUESTS", "2")
    clock = FakeClock()
    quota = _quota.Quota(clock=clock)
    assert quota.check("probe").allowed
    assert quota.check("probe").allowed
    assert not quota.check("probe").allowed
    clock.advance(_quota.DEFAULT_WINDOW_SECONDS + 1)
    assert quota.check("probe").allowed


def test_quota_is_separate_for_each_tenant_and_each_adapter(monkeypatch):
    monkeypatch.setenv("ADAPTER_QUOTA_REQUESTS", "1")
    quota = _quota.Quota(clock=FakeClock())
    assert quota.check("probe", "tenant-a").allowed
    assert not quota.check("probe", "tenant-a").allowed
    assert quota.check("probe", "tenant-b").allowed
    assert quota.check("other", "tenant-a").allowed


def test_tenant_scope_attributes_calls_and_unscoped_calls_share_one_bucket(monkeypatch):
    monkeypatch.setenv("ADAPTER_QUOTA_REQUESTS", "1")
    assert _quota.current_tenant() == _quota.UNSCOPED_TENANT
    with _quota.tenant_scope(42) as tenant:
        assert tenant == "42" and _quota.current_tenant() == "42"
        assert _quota.check("probe").allowed
        assert not _quota.check("probe").allowed
    assert _quota.current_tenant() == _quota.UNSCOPED_TENANT
    assert _quota.check("probe").allowed
    assert not _quota.check("probe").allowed


@pytest.mark.parametrize(
    "name,value,expected",
    [
        ("ADAPTER_QUOTA_REQUESTS", "0", _quota.DEFAULT_REQUESTS_PER_WINDOW),
        ("ADAPTER_QUOTA_REQUESTS", "-4", _quota.DEFAULT_REQUESTS_PER_WINDOW),
        ("ADAPTER_QUOTA_REQUESTS", "lots", _quota.DEFAULT_REQUESTS_PER_WINDOW),
        ("ADAPTER_QUOTA_REQUESTS", "7", 7),
        ("ADAPTER_QUOTA_WINDOW_SECONDS", "0", _quota.DEFAULT_WINDOW_SECONDS),
        ("ADAPTER_QUOTA_WINDOW_SECONDS", "nan", _quota.DEFAULT_WINDOW_SECONDS),
        ("ADAPTER_QUOTA_WINDOW_SECONDS", "90", 90.0),
    ],
)
def test_quota_configuration_is_clamped(monkeypatch, name, value, expected):
    monkeypatch.setenv(name, value)
    policy = _quota.policy_from_env()
    assert getattr(policy, "requests" if "REQUESTS" in name else "window_seconds") == expected


def test_quota_can_be_switched_off_explicitly(monkeypatch):
    monkeypatch.setenv("ADAPTER_QUOTA_ENABLED", "off")
    monkeypatch.setenv("ADAPTER_QUOTA_REQUESTS", "1")
    quota = _quota.Quota(clock=FakeClock())
    assert all(quota.check("probe").allowed for _ in range(5))


def test_quota_refuses_without_sending_and_reports_the_wait(http, configured, monkeypatch):
    monkeypatch.setenv("ADAPTER_QUOTA_REQUESTS", "1")
    adapter = ALL_ADAPTERS[0]
    adapter.call("GET", "/probe")
    with pytest.raises(RateLimited, match=rf"^{adapter.key}: rate limit exceeded$") as raised:
        adapter.call("GET", "/probe")
    assert len(http.requests) == 1
    assert 0 < raised.value.retry_after <= _quota.DEFAULT_WINDOW_SECONDS
    assert isinstance(raised.value, IntegrationError)


@pytest.mark.parametrize("adapter", ALL_ADAPTERS, ids=ADAPTER_IDS)
def test_every_adapter_uses_the_shared_timeout(http, configured, adapter, monkeypatch):
    monkeypatch.setenv("ADAPTER_HTTP_TIMEOUT_SECONDS", "9")
    adapter.call("GET", "/probe")
    timeout = http.requests[0].extensions["timeout"]
    assert timeout == dict.fromkeys(("connect", "read", "write", "pool"), 9.0)


@pytest.mark.parametrize("adapter", ALL_ADAPTERS, ids=ADAPTER_IDS)
def test_every_adapter_retries_a_busy_provider(http, configured, adapter):
    http.replies = [httpx.Response(503), httpx.Response(200, json={})]
    assert adapter.call("GET", "/probe").status_code == 200
    assert len(http.requests) == 2


@pytest.mark.parametrize("adapter", ALL_ADAPTERS, ids=ADAPTER_IDS)
def test_every_adapter_waits_for_retry_after(http, configured, adapter, monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(base_module, "sleep", slept.append)
    http.replies = [httpx.Response(429, headers={"Retry-After": "4"}),
                    httpx.Response(200, json={})]
    adapter.call("GET", "/probe")
    assert slept == [4.0]


@pytest.mark.parametrize("adapter", ALL_ADAPTERS, ids=ADAPTER_IDS)
def test_every_adapter_shares_one_tenant_quota(http, configured, adapter, monkeypatch):
    monkeypatch.setenv("ADAPTER_QUOTA_REQUESTS", "2")
    with _quota.tenant_scope("tenant-a"):
        adapter.call("GET", "/probe")
        adapter.call("GET", "/probe")
        with pytest.raises(RateLimited):
            adapter.call("GET", "/probe")
    assert len(http.requests) == 2
    with _quota.tenant_scope("tenant-b"):
        assert adapter.call("GET", "/probe").status_code == 200


@pytest.mark.parametrize("adapter", ALL_ADAPTERS, ids=ADAPTER_IDS)
def test_a_retry_counts_against_the_quota(http, configured, adapter, monkeypatch):
    monkeypatch.setenv("ADAPTER_QUOTA_REQUESTS", "2")
    http.replies = [httpx.Response(503), httpx.Response(200, json={})]
    adapter.call("GET", "/probe")
    http.replies = []
    with pytest.raises(RateLimited):
        adapter.call("GET", "/probe")
    assert len(http.requests) == 2


def test_declared_idempotency_key_reaches_the_transport_and_is_retryable(http, monkeypatch):
    monkeypatch.setenv("KEYED_TOKEN", "fake")
    http.replies = [httpx.Response(429), httpx.Response(200, json={})]
    KeyedAdapter().execute("keyed_write", {"idempotency_key": "order-7"})
    assert [request.headers["Idempotency-Key"] for request in http.requests] == ["order-7"] * 2


def test_undeclared_idempotency_key_is_not_sent(http, monkeypatch):
    monkeypatch.setenv("KEYED_TOKEN", "fake")
    KeyedAdapter().execute("keyed_plain", {"idempotency_key": "order-7"})
    assert "Idempotency-Key" not in http.requests[0].headers


def test_an_explicit_key_beats_the_declared_one(http, monkeypatch):
    monkeypatch.setenv("KEYED_TOKEN", "fake")
    adapter = KeyedAdapter()

    def _execute(action, params):
        response = adapter.call("POST", "/items", json={}, idempotency_key="explicit-1")
        return adapter.result(action, None, adapter.json(response))

    monkeypatch.setattr(adapter, "_execute", _execute)
    adapter.execute("keyed_write", {"idempotency_key": "declared-1"})
    assert http.requests[0].headers["Idempotency-Key"] == "explicit-1"


def test_the_declared_key_is_cleared_after_the_call(http, monkeypatch):
    monkeypatch.setenv("KEYED_TOKEN", "fake")
    adapter = KeyedAdapter()
    adapter.execute("keyed_write", {"idempotency_key": "order-7"})
    adapter.call("POST", "/items", json={})
    assert "Idempotency-Key" not in http.requests[1].headers
