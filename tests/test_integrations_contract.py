"""Registry and transport invariants shared by all IT department adapters."""
from __future__ import annotations

import json
import logging
import re
from dataclasses import FrozenInstanceError

import httpcore
import httpx
import pytest

from app.integrations.adapters import ALL_ADAPTERS, get_adapter
from app.integrations.adapters.base import Adapter, IntegrationError, NotConfigured
from app.integrations.adapters.youtube_data import ADAPTER as YOUTUBE


class ExampleAdapter(Adapter):
    key = "example"
    department = "lead_research"
    auth = ("EXAMPLE_ADAPTER_TOKEN",)
    base_url = "https://example.invalid/api"

    def tools(self):
        return [{
            "name": "example_lookup",
            "description": "Look up records.",
            "input_schema": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        }]

    def _execute(self, action, params):
        response = self.call(
            "GET", f"/token/{self.secret(self.auth[0])}",
            params={"query": params["query"], "api_key": self.secret(self.auth[0])},
        )
        payload = self.json(response)
        return self.result(action, payload.get("id"), payload)


def mock_http(monkeypatch, handler):
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request",
        lambda _self, request: transport.handle_request(request),
    )


def fail_if_requested(_request):
    pytest.fail("Unexpected HTTP request")


def test_every_adapter_has_unique_registered_tool_metadata():
    keys, names = set(), set()
    assert {item.department for item in ALL_ADAPTERS} == {
        "calling", "outreach", "sales", "lead_research", "content",
    }
    for adapter in ALL_ADAPTERS:
        assert isinstance(adapter, Adapter)
        assert re.fullmatch(r"[a-z][a-z0-9_]*", adapter.key)
        assert adapter.key not in keys
        keys.add(adapter.key)
        assert get_adapter(adapter.key) is adapter
        assert isinstance(adapter.auth, tuple) and adapter.auth
        assert all(re.fullmatch(r"[A-Z][A-Z0-9_]*", env) for env in adapter.auth)
        assert adapter.base_url.startswith("https://")
        assert adapter.tools()
        for tool in adapter.tools():
            assert {"name", "description", "input_schema"} <= tool.keys()
            name = tool["name"]
            assert re.fullmatch(r"[A-Za-z0-9_-]{1,128}", name)
            assert name not in names
            names.add(name)
            assert isinstance(tool["description"], str) and tool["description"].strip()
            schema = tool["input_schema"]
            assert schema["type"] == "object"
            properties = schema.get("properties", {})
            assert isinstance(properties, dict)
            assert set(schema.get("required", ())) <= properties.keys()
            json.dumps(schema, allow_nan=False)
    assert get_adapter("unsupported_provider") is None


@pytest.mark.parametrize("adapter", ALL_ADAPTERS, ids=lambda adapter: adapter.key)
def test_unconfigured_adapters_never_send(monkeypatch, adapter):
    mock_http(monkeypatch, fail_if_requested)
    for env in adapter.auth:
        monkeypatch.delenv(env, raising=False)
    assert not adapter.configured()
    for tool in adapter.tools():
        with pytest.raises(NotConfigured, match=rf"^{adapter.key}: not configured$"):
            adapter.execute(tool["name"], {})
    for env in adapter.auth:
        monkeypatch.setenv(env, "fake")
    monkeypatch.setenv(adapter.auth[0], "   ")
    assert not adapter.configured()


def test_late_config_changed_without_recreating_adapter(monkeypatch):
    adapter = ExampleAdapter()
    mock_http(monkeypatch, fail_if_requested)
    monkeypatch.delenv("EXAMPLE_ADAPTER_TOKEN", raising=False)
    assert not adapter.configured()
    monkeypatch.setenv("EXAMPLE_ADAPTER_TOKEN", "first-fake-token")
    assert adapter.configured()
    assert adapter.secret("EXAMPLE_ADAPTER_TOKEN") == "first-fake-token"
    monkeypatch.setenv("EXAMPLE_ADAPTER_TOKEN", "second-fake-token")
    assert adapter.secret("EXAMPLE_ADAPTER_TOKEN") == "second-fake-token"
    for action, params, problem in [
        ("wrong", {}, "unknown action"),
        ("example_lookup", [], "params must be an object"),
        ("example_lookup", {}, "missing required input"),
    ]:
        with pytest.raises(IntegrationError, match=problem):
            adapter.execute(action, params)


@pytest.mark.parametrize("payload,reference", [({"rows": []}, ""), ({"id": 0}, "0")])
def test_request_timeout_reference_and_no_credential_logging(monkeypatch, caplog, payload, reference):
    token = "fake-token-for-path-and-query"
    monkeypatch.setenv("EXAMPLE_ADAPTER_TOKEN", token)

    def handler(request):
        assert request.method == "GET"
        assert request.url.host == "example.invalid"
        assert request.url.path == f"/api/token/{token}"
        assert dict(request.url.params) == {"api_key": token, "query": "sample"}
        assert request.extensions["timeout"] == dict.fromkeys(("connect", "read", "write", "pool"), 15.0)
        return httpx.Response(200, json=payload)

    mock_http(monkeypatch, handler)
    with caplog.at_level(logging.DEBUG):
        result = ExampleAdapter().execute("example_lookup", {"query": "sample"})
    assert (result.ok, result.provider, result.action, result.reference, result.raw) == (
        True, "example", "example_lookup", reference, payload,
    )
    assert token not in caplog.text
    with pytest.raises(FrozenInstanceError):
        result.reference = "edited"


@pytest.mark.parametrize("scenario,message", [
    ("HTTP 302", "example: HTTP 302"),
    ("HTTP 403", "example: HTTP 403"),
    ("timeout", "example: request failed"),
    ("malformed", "example: invalid JSON response"),
    ("nonobject", "example: expected a JSON object"),
])
def test_error_is_safe_and_retries_only_transient_read_failures(monkeypatch, caplog, scenario, message):
    token = "fake-token-must-not-leak"
    monkeypatch.setenv("EXAMPLE_ADAPTER_TOKEN", token)
    monkeypatch.setenv("ADAPTER_RETRY_BASE_SECONDS", "0")
    requests = []

    def handler(request):
        requests.append(request)
        if scenario == "HTTP 302":
            return httpx.Response(302, headers={"location": f"https://other.invalid/{token}"})
        if scenario == "HTTP 403":
            return httpx.Response(403, json={"detail": f"auth mistake: {token}"})
        if scenario == "timeout":
            raise httpx.ReadTimeout(f"timeout on {request.url}", request=request)
        if scenario == "malformed":
            return httpx.Response(200, content=f"malformed: {token}")
        return httpx.Response(200, json=[token])

    mock_http(monkeypatch, handler)
    with caplog.at_level(logging.DEBUG), pytest.raises(IntegrationError) as raised:
        ExampleAdapter().execute("example_lookup", {"query": "sample"})
    assert str(raised.value) == message
    assert raised.value.__cause__ is None
    assert token not in caplog.text
    # A read that could not reach the provider is retried within the bounded
    # budget. A redirect, an auth failure or a malformed body answers the same
    # way again, so it reaches the caller after one attempt.
    assert len(requests) == (3 if scenario == "timeout" else 1)


@pytest.mark.parametrize("case", ["accepted", "redirect", "transport_failure"])
def test_real_httpcore_debug_trace_does_not_log_private_upload_uri(monkeypatch, caplog, case):
    token = "fake-youtube-bearer-for-transport-test"
    session = "fake-private-upload-session"
    location = f"https://www.googleapis.com/upload/youtube/v3/videos?upload_id={session}"
    monkeypatch.setenv("YOUTUBE_ACCESS_TOKEN", token)
    connections = []

    def connect(_backend, *, host, **_kwargs):
        connections.append(host)
        if case == "transport_failure":
            raise httpcore.ConnectError(f"provider connection failed: {token}")
        status = "200 OK" if case == "accepted" else "307 Temporary Redirect"
        packet = f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nLocation: {location}\r\n\r\n"
        return httpcore.MockStream([packet.encode("ascii")])

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", connect)
    with caplog.at_level(logging.DEBUG):
        inputs = {"title": "Demo", "content_length": 100, "content_type": "video/mp4", "made_for_kids": False}
        if case == "accepted":
            result = YOUTUBE.execute("youtube_data_init_upload", inputs)
            assert result.ok and result.reference == "" and result.raw["upload_url"] == location
            assert session not in repr(result)
        else:
            with pytest.raises(IntegrationError, match=r"^youtube_data: (HTTP 307|request failed)$") as raised:
                YOUTUBE.execute("youtube_data_init_upload", inputs)
            assert token not in str(raised.value) and session not in str(raised.value)
    expected_event = "connect_tcp.failed" if case == "transport_failure" else "receive_response_headers.complete"
    assert expected_event in caplog.text  # Ensure the real dependency emitted debug traces.
    assert token not in caplog.text and session not in caplog.text
    assert connections == ["www.googleapis.com"]


@pytest.mark.parametrize("path,base_url", [
    ("https://other.invalid/path", None),
    ("//other.invalid/path", None),
    ("/safe/%2e%2e/other", None),
    ("/safe", "http://example.invalid"),
    ("/safe", "https://login:password@example.invalid"),
])
def test_unsafe_url_forms_are_rejected_before_transport(monkeypatch, path, base_url):
    monkeypatch.setenv("EXAMPLE_ADAPTER_TOKEN", "fake")
    mock_http(monkeypatch, fail_if_requested)
    with pytest.raises(IntegrationError, match=r"^example: request failed$"):
        ExampleAdapter().call("GET", path, base_url=base_url)
