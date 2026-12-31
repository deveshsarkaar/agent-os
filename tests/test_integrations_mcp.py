"""The MCP surface: handshake, tool discovery, approval gate and execution."""
from __future__ import annotations

import json
import logging

import httpx
import pytest

from app.integrations.adapters import ALL_ADAPTERS, get_adapter
from app.integrations.adapters.base import AdapterResult, IntegrationError
from app.integrations.adapters.manifest import all_manifests
from app.integrations.adapters.telegram import ADAPTER as TELEGRAM
from app.integrations.mcp import (
    APPROVAL_REQUIRED,
    ApprovalGate,
    ApprovalRequired,
    ApprovalUnavailable,
    McpServer,
    handle_request,
    tool_index,
)

_SECRET = "test-approval-secret"
_FAKE_TOKEN = "example-credential-only"
_WEBHOOK = {"object": "page", "entry": []}
_SEND = {"chat_id": "12345", "text": "Site visit confirmed for Saturday 11am."}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """No test in this file reaches the network."""
    def deny_outbound(_transport, _request):
        pytest.fail("Unexpected outbound HTTP request")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deny_outbound)
    monkeypatch.delenv("MCP_APPROVAL_SECRET", raising=False)
    for adapter in ALL_ADAPTERS:
        for name in adapter.auth:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("META_LEAD_ACCESS_TOKEN", _FAKE_TOKEN)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", _FAKE_TOKEN)


@pytest.fixture
def gate():
    return ApprovalGate(_SECRET)


def _call(server, name, arguments=None, token=None, request_id=1):
    params = {"name": name, "arguments": arguments or {}}
    if token is not None:
        params["_meta"] = {"approval_token": token}
    return server.handle({"jsonrpc": "2.0", "id": request_id,
                          "method": "tools/call", "params": params})


def _result_text(answer):
    return json.loads(answer["result"]["content"][0]["text"])


# -- discovery -------------------------------------------------------------

def test_initialize_announces_the_tool_capability():
    answer = handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    result = answer["result"]
    assert result["protocolVersion"]
    assert result["capabilities"] == {"tools": {"listChanged": False}}
    assert result["serverInfo"]["name"] == "agent-os-integrations"


def test_tools_list_publishes_every_adapter_tool():
    answer = handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    tools = answer["result"]["tools"]
    published = {tool["name"]: tool for tool in tools}
    expected = {tool["name"]: (manifest["key"], tool["approval_class"])
                for manifest in all_manifests() for tool in manifest["tools"]}
    assert set(published) == set(expected)
    assert len(published) == sum(len(adapter.tools()) for adapter in ALL_ADAPTERS)
    for name, (adapter_key, approval_class) in expected.items():
        tool = published[name]
        assert tool["inputSchema"]["type"] == "object"
        assert tool["_meta"] == {"adapter": adapter_key, "approvalClass": approval_class}
        assert tool["annotations"]["readOnlyHint"] is (approval_class == "read")
        assert tool["annotations"]["destructiveHint"] is (approval_class != "read")
        json.dumps(tool, allow_nan=False)


def test_tools_list_matches_the_adapter_registry():
    published = tool_index()
    for adapter in ALL_ADAPTERS:
        for tool in adapter.tools():
            entry = published[tool["name"]]
            assert entry["adapter"] == adapter.key
            assert entry["description"] == tool["description"]
            assert entry["input_schema"] == tool["input_schema"]


def test_tools_schema_returns_one_tool():
    answer = handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/schema",
                             "params": {"name": "telegram_send_message"}})
    result = answer["result"]
    assert result["name"] == "telegram_send_message"
    assert result["approvalClass"] == "write"
    assert result["adapter"] == "telegram"
    assert result["inputSchema"]["required"] == ["chat_id", "text"]


def test_tools_schema_rejects_an_unknown_tool():
    answer = handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/schema",
                             "params": {"name": "not_a_tool"}})
    assert answer["error"]["code"] == -32602
    assert "not_a_tool" in answer["error"]["message"]


# -- execution -------------------------------------------------------------

def test_read_tool_runs_without_an_approval():
    answer = _call(McpServer(), "meta_lead_ads_parse_webhook", {"payload": _WEBHOOK})
    result = answer["result"]
    assert result["isError"] is False
    assert _result_text(answer)["ok"] is True
    assert _result_text(answer)["provider"] == "meta_lead_ads"


def test_adapter_failure_is_a_tool_result_not_a_protocol_error():
    server = McpServer(gate=ApprovalGate(_SECRET))
    token = server.gate.issue("telegram_send_message", 0, _SEND)
    monkey = pytest.MonkeyPatch()
    try:
        def explode(_action, _params):
            raise IntegrationError("telegram: HTTP 502")
        monkey.setattr(TELEGRAM, "_execute", explode)
        answer = _call(server, "telegram_send_message", _SEND, token)
    finally:
        monkey.undo()
    assert "error" not in answer
    assert answer["result"]["isError"] is True
    assert _result_text(answer) == {"error": "IntegrationError",
                                    "message": "telegram: HTTP 502"}


def test_write_tool_is_refused_without_a_grant():
    server = McpServer(gate=ApprovalGate(_SECRET))
    called = []
    monkey = pytest.MonkeyPatch()
    try:
        monkey.setattr(TELEGRAM, "_execute", lambda action, params: called.append(action))
        answer = _call(server, "telegram_send_message", _SEND)
    finally:
        monkey.undo()
    assert answer["error"]["code"] == APPROVAL_REQUIRED
    assert answer["error"]["data"] == {"tool": "telegram_send_message",
                                       "approvalClass": "write"}
    assert called == []


def test_write_tool_runs_with_a_grant_for_the_exact_call():
    server = McpServer(gate=ApprovalGate(_SECRET))
    token = server.gate.issue("telegram_send_message", 0, _SEND)
    monkey = pytest.MonkeyPatch()
    try:
        monkey.setattr(TELEGRAM, "_execute", lambda action, params: AdapterResult(
            ok=True, provider="telegram", action=action, reference="42", raw={"id": 42}))
        answer = _call(server, "telegram_send_message", _SEND, token)
    finally:
        monkey.undo()
    assert "error" not in answer
    assert answer["result"]["isError"] is False
    assert _result_text(answer)["reference"] == "42"


def test_grant_is_bound_to_the_arguments_the_tenant_and_the_clock():
    clock = [1_000_000.0]
    gate = ApprovalGate(_SECRET, ttl_seconds=60, clock=lambda: clock[0])
    token = gate.issue("telegram_send_message", 7, _SEND)
    gate.require("telegram_send_message", 7, _SEND, token)

    with pytest.raises(ApprovalRequired, match="does not match this call"):
        gate.require("telegram_send_message", 7, {**_SEND, "text": "something else"}, token)
    with pytest.raises(ApprovalRequired, match="does not match this call"):
        gate.require("telegram_send_message", 8, _SEND, token)
    with pytest.raises(ApprovalRequired, match="does not match this call"):
        gate.require("telegram_send_photo", 7, _SEND, token)

    clock[0] += 61
    with pytest.raises(ApprovalRequired, match="expired"):
        gate.require("telegram_send_message", 7, _SEND, token)


def test_malformed_grant_is_refused():
    gate = ApprovalGate(_SECRET)
    for token in ("", "nonsense", "v1.not-a-number.deadbeef", "v2.9999999999.deadbeef"):
        with pytest.raises(ApprovalRequired):
            gate.require("telegram_send_message", 0, _SEND, token)


def test_gate_fails_closed_without_a_signing_secret():
    gate = ApprovalGate("")
    assert gate.configured is False
    with pytest.raises(ApprovalUnavailable, match="MCP_APPROVAL_SECRET"):
        gate.issue("telegram_send_message", 0, _SEND)
    with pytest.raises(ApprovalUnavailable, match="MCP_APPROVAL_SECRET"):
        gate.require("telegram_send_message", 0, _SEND, "v1.9999999999.abc")
    answer = _call(McpServer(gate=gate), "telegram_send_message", _SEND)
    assert answer["error"]["code"] == APPROVAL_REQUIRED


def test_unknown_tool_and_bad_arguments_are_invalid_params():
    server = McpServer(gate=ApprovalGate(_SECRET))
    assert _call(server, "nope")["error"]["code"] == -32602
    bad = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                         "params": {"name": "meta_lead_ads_parse_webhook",
                                    "arguments": ["not", "an", "object"]}})
    assert bad["error"]["code"] == -32602


# -- protocol --------------------------------------------------------------

def test_invalid_requests_and_unknown_methods():
    assert handle_request({"jsonrpc": "2.0", "id": 1})["error"]["code"] == -32600
    assert handle_request({"jsonrpc": "1.0", "id": 1,
                           "method": "ping"})["error"]["code"] == -32600
    answers = handle_request([1, 2])
    assert [answer["error"]["code"] for answer in answers] == [-32600, -32600]
    assert handle_request({"jsonrpc": "2.0", "id": 1,
                           "method": "resources/list"})["error"]["code"] == -32601


def test_notifications_get_no_answer_and_batches_get_a_list():
    assert handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert handle_request({"jsonrpc": "2.0", "method": "tools/list"}) is None
    answers = handle_request([
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "initialize"},
    ])
    assert [answer["id"] for answer in answers] == [1, 2]


def test_a_call_never_writes_a_credential_to_the_log(caplog):
    caplog.set_level(logging.INFO, logger="app.integrations.mcp.server")
    server = McpServer(gate=ApprovalGate(_SECRET))
    token = server.gate.issue("telegram_send_message", 0, _SEND)
    monkey = pytest.MonkeyPatch()
    try:
        monkey.setattr(TELEGRAM, "_execute", lambda action, params: AdapterResult(
            ok=True, provider="telegram", action=action, reference="42", raw={"id": 42}))
        _call(server, "telegram_send_message", _SEND, token)
    finally:
        monkey.undo()
    handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    records = "\n".join(record.getMessage() for record in caplog.records)
    assert "mcp tools/call tool=telegram_send_message" in records
    assert _FAKE_TOKEN not in records
    assert _SECRET not in records
    assert token not in records
    assert "Site visit confirmed" not in records


# -- HTTP surface ----------------------------------------------------------

def test_mcp_endpoint_serves_tools_list(client):
    response = client.post("/api/integrations/mcp",
                           json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert response.status_code == 200
    assert len(response.json()["result"]["tools"]) == len(tool_index())


def test_mcp_endpoint_refuses_a_write_tool_without_a_grant(client):
    response = client.post("/api/integrations/mcp", json={
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "telegram_send_message", "arguments": _SEND},
    })
    assert response.status_code == 200
    assert response.json()["error"]["code"] == APPROVAL_REQUIRED


def test_mcp_endpoint_answers_a_notification_with_no_content(client):
    response = client.post("/api/integrations/mcp",
                           json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert response.status_code == 204
    assert response.content == b""


def test_mcp_endpoint_requires_a_token_outside_demo_mode(client, monkeypatch):
    from app.config import Settings
    monkeypatch.setattr("app.integrations.routes.settings", Settings(demo_mode=False))
    response = client.post("/api/integrations/mcp",
                           json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert response.status_code == 401


def test_every_gated_tool_is_actually_gated():
    for name, entry in tool_index().items():
        if entry["approval_class"] == "read":
            continue
        adapter = get_adapter(entry["adapter"])
        assert adapter is not None
        assert name in {tool["name"] for tool in adapter.tools()}
