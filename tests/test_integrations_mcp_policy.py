"""The MCP server consults the approval policy on every gated call.

The HMAC token still proves the approval; the policy supplies the tool's
approval class and keeps the audit row. No test here reaches the network.
"""
from __future__ import annotations

import json

import httpx
import pytest

from app.integrations.adapters import ALL_ADAPTERS
from app.integrations.mcp import ApprovalGate, McpServer
from app.integrations.mcp import server as mcp_server
from app.integrations.policy import ApprovalPolicy, InMemoryAuditLog

_SECRET = "test-approval-secret"
_FAKE_TOKEN = "123456:test-token"
_SEND = {"chat_id": "12345", "text": "Site visit confirmed for Saturday 11am."}
_SERPER_OK = {"organic": [{"title": "3BHK in Vijay Nagar", "link": "https://example.invalid/1"}]}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny_outbound(_transport, _request):
        pytest.fail("Unexpected outbound HTTP request")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deny_outbound)
    monkeypatch.delenv("MCP_APPROVAL_SECRET", raising=False)
    for adapter in ALL_ADAPTERS:
        for name in adapter.auth:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", _FAKE_TOKEN)
    monkeypatch.setenv("SERPER_API_KEY", "fake-key")
    monkeypatch.setenv("HEYGEN_API_KEY", "fake-key")


def fake_http(monkeypatch, status, response):
    requests = []

    def capture(_transport, request):
        requests.append(request)
        return httpx.Response(status, json=response)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", capture)
    return requests


@pytest.fixture
def audit() -> InMemoryAuditLog:
    return InMemoryAuditLog()


@pytest.fixture
def server(audit) -> McpServer:
    return McpServer(tenant_id=4, gate=ApprovalGate(_SECRET), policy=ApprovalPolicy(audit=audit))


def _call(server, name, arguments=None, token=None):
    params = {"name": name, "arguments": arguments or {}}
    if token is not None:
        params["_meta"] = {"approval_token": token}
    return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})


def test_the_server_consults_a_policy_by_default():
    assert isinstance(McpServer().policy, ApprovalPolicy)


def test_an_approved_call_leaves_an_allowed_audit_row(monkeypatch, server, audit):
    requests = fake_http(monkeypatch, 200, {"ok": True, "result": {"message_id": 21}})
    token = server.gate.issue("telegram_send_message", 4, _SEND)
    answer = _call(server, "telegram_send_message", _SEND, token)
    assert answer["result"]["isError"] is False
    assert len(requests) == 1
    row = audit.last()
    assert row is not None
    assert (row.outcome, row.reason, row.tool, row.approval_class) == (
        "allowed", "approved", "telegram_send_message", "write")
    assert row.tenant_id == "4" and row.actor == "mcp"
    assert _SEND["text"] not in row.as_json()


def test_a_call_without_a_token_leaves_a_blocked_row(monkeypatch, server, audit):
    requests = fake_http(monkeypatch, 200, {"ok": True, "result": {"message_id": 21}})
    answer = _call(server, "telegram_send_message", _SEND)
    assert answer["error"]["code"] == -32002
    assert requests == []
    row = audit.last()
    assert row is not None
    assert (row.outcome, row.tool, row.approval_class) == ("blocked", "telegram_send_message", "write")
    assert row.reason.startswith("approval required")


def test_a_paid_tool_is_audited_with_its_paid_class(monkeypatch, server, audit):
    fake_http(monkeypatch, 200, {"data": {"video_id": "vid_123"}})
    arguments = {"avatar_id": "a", "voice_id": "v", "script": "s"}
    token = server.gate.issue("heygen_create_avatar_video", 4, arguments)
    answer = _call(server, "heygen_create_avatar_video", arguments, token)
    assert answer["result"]["isError"] is False
    row = audit.last()
    assert row is not None and row.approval_class == "paid" and row.outcome == "allowed"


def test_a_read_call_is_not_a_gated_call(monkeypatch, server, audit):
    fake_http(monkeypatch, 200, _SERPER_OK)
    answer = _call(server, "serper_search", {"query": "flats in indore"})
    assert answer["result"]["isError"] is False
    assert audit.rows() == []


def test_a_tool_the_policy_cannot_classify_is_refused(monkeypatch, server, audit):
    fake_http(monkeypatch, 200, {"ok": True, "result": {"message_id": 21}})
    monkeypatch.setattr(mcp_server, "tool_index", lambda: {
        "telegram_send_message_legacy": {
            "name": "telegram_send_message_legacy",
            "description": "A tool no manifest declares.",
            "input_schema": {"type": "object", "properties": {}},
            "approval_class": "write",
            "adapter": "telegram",
        },
    })
    token = server.gate.issue("telegram_send_message_legacy", 4, _SEND)
    answer = _call(server, "telegram_send_message_legacy", _SEND, token)
    assert answer["error"]["code"] == -32002
    assert "no approval class" in answer["error"]["message"]
    assert audit.rows() == []


def test_the_recorded_class_is_the_manifest_class(server, audit):
    for name, entry in mcp_server.tool_index().items():
        if entry["approval_class"] not in ("write", "paid"):
            continue
        policy = server.policy.record_call(
            tenant_id=4, tool=name, params={}, outcome="blocked", reason="test", actor="mcp",
        )
        assert policy.approval_class == entry["approval_class"]
        assert policy.adapter == entry["adapter"]
    assert json.dumps([row.as_dict() for row in audit.rows()], default=str)
