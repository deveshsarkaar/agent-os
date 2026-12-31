"""Approval policy: one class per adapter tool, enforced and audited.

The registry must cover every tool the adapters publish, a read must run on its
own, and a write or paid call must not reach a provider until the tenant has
approved that exact call. No test here touches the network.
"""
from __future__ import annotations

import json

import httpx
import pytest

from app.integrations.adapters.manifest import APPROVAL_CLASSES, all_manifests
from app.integrations.policy import (
    InMemoryAuditLog,
    McpToolGate,
    ApprovalPolicy,
    ApprovalRequired,
    PolicyError,
    UnknownTool,
    approval_covers,
    load_tool_policies,
    params_digest,
    tool_policies,
)

SERPER_OK = {"organic": [{"title": "3BHK in Vijay Nagar", "link": "https://example.invalid/1"}]}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(_transport, _request):
        pytest.fail("Unexpected outbound provider request")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deny)


def fake_http(monkeypatch, status, response):
    requests = []

    def capture(_transport, request):
        requests.append(request)
        return httpx.Response(status, json=response)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", capture)
    return requests


class Clock:
    def __init__(self, now: float = 1_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def audit() -> InMemoryAuditLog:
    return InMemoryAuditLog()


@pytest.fixture
def policy(audit) -> ApprovalPolicy:
    return ApprovalPolicy(audit=audit)


# -- registry -----------------------------------------------------------

def test_registry_covers_every_published_tool():
    registry = tool_policies()
    published = {
        tool["name"]: (manifest["key"], tool["approval_class"])
        for manifest in all_manifests()
        for tool in manifest["tools"]
    }
    assert set(registry) == set(published)
    for name, (adapter, approval_class) in published.items():
        assert registry[name].adapter == adapter
        assert registry[name].approval_class == approval_class
        assert registry[name].approval_class in APPROVAL_CLASSES
        assert registry[name].description
        assert registry[name].input_schema["type"] == "object"


def test_registry_refuses_a_duplicate_tool_name():
    manifests = [
        {"key": "one", "tools": [{"name": "shared_tool", "description": "a",
                                  "approval_class": "read", "input_schema": {"type": "object"}}]},
        {"key": "two", "tools": [{"name": "shared_tool", "description": "b",
                                  "approval_class": "write", "input_schema": {"type": "object"}}]},
    ]
    with pytest.raises(PolicyError, match="two adapters"):
        load_tool_policies(manifests)


def test_registry_refuses_an_unknown_approval_class():
    manifests = [{"key": "one", "tools": [{"name": "some_tool", "description": "a",
                                           "approval_class": "free", "input_schema": {"type": "object"}}]}]
    with pytest.raises(PolicyError, match="unknown approval class"):
        load_tool_policies(manifests)


def test_unknown_tool_is_refused_and_audited(policy, audit):
    with pytest.raises(UnknownTool):
        policy.authorize(tenant_id=1, tool="not_a_tool", params={})
    row = audit.last()
    assert row is not None and row.outcome == "blocked" and row.reason == "unknown_tool"


def test_approval_covers_only_upwards():
    assert approval_covers("read", "read")
    assert approval_covers("paid", "write")
    assert not approval_covers("write", "paid")
    assert not approval_covers("read", "write")


# -- argument digest ----------------------------------------------------

def test_digest_ignores_key_order_and_tracks_values():
    assert params_digest({"a": 1, "b": "two"}) == params_digest({"b": "two", "a": 1})
    assert params_digest({"a": 1}) != params_digest({"a": 2})
    assert len(params_digest({})) == 64


def test_digest_refuses_arguments_it_cannot_canonicalise():
    with pytest.raises(PolicyError):
        params_digest({"when": {1, 2}})  # type: ignore[dict-item]


# -- read tools ---------------------------------------------------------

def test_read_tool_runs_without_approval(policy, audit):
    decision = policy.authorize(
        tenant_id=7, tool="serper_search", params={"query": "flats in indore"}, actor="agent-1",
    )
    assert decision.allowed and decision.reason == "read"
    assert decision.approval_class == "read"
    assert decision.adapter == "serper"
    row = audit.last()
    assert row is not None
    assert (row.outcome, row.reason, row.tenant_id, row.actor) == ("allowed", "read", "7", "agent-1")


def test_read_tool_needs_no_approval_request(policy):
    with pytest.raises(PolicyError, match="need no approval"):
        policy.request(tenant_id=7, tool="serper_search", params={"query": "x"})


# -- write tools --------------------------------------------------------

def test_write_tool_is_blocked_without_a_grant(policy, audit):
    with pytest.raises(ApprovalRequired) as blocked:
        policy.authorize(tenant_id=3, tool="telegram_send_message", params={"chat_id": 1, "text": "hi"})
    assert blocked.value.reason == "approval_required"
    assert blocked.value.approval_class == "write"
    row = audit.last()
    assert row is not None and row.outcome == "blocked" and row.reason == "approval_required"


def test_approved_write_runs_once(policy, audit):
    params = {"chat_id": 1, "text": "hi"}
    request = policy.request(tenant_id=3, tool="telegram_send_message", params=params, requested_by="agent-1")
    assert request.params_digest == params_digest(params)
    grant = policy.approve(request, approved_by="owner")
    decision = policy.authorize(tenant_id=3, tool="telegram_send_message", params=params, grant_id=grant.id)
    assert decision.allowed and decision.reason == "approved" and decision.grant_id == grant.id
    with pytest.raises(ApprovalRequired) as second:
        policy.authorize(tenant_id=3, tool="telegram_send_message", params=params, grant_id=grant.id)
    assert second.value.reason == "used_grant"
    assert [row.outcome for row in audit.rows()] == ["requested", "approved", "allowed", "blocked"]


def test_grant_is_bound_to_the_arguments(policy):
    request = policy.request(tenant_id=3, tool="telegram_send_message", params={"chat_id": 1, "text": "hi"})
    grant = policy.approve(request, approved_by="owner")
    with pytest.raises(ApprovalRequired) as blocked:
        policy.authorize(
            tenant_id=3, tool="telegram_send_message",
            params={"chat_id": 1, "text": "something else"}, grant_id=grant.id,
        )
    assert blocked.value.reason == "digest_mismatch"


def test_grant_is_bound_to_the_tenant_and_the_tool(policy):
    request = policy.request(tenant_id=3, tool="telegram_send_message", params={"chat_id": 1, "text": "hi"})
    grant = policy.approve(request, approved_by="owner")
    with pytest.raises(ApprovalRequired) as other_tenant:
        policy.authorize(
            tenant_id=4, tool="telegram_send_message", params={"chat_id": 1, "text": "hi"}, grant_id=grant.id,
        )
    assert other_tenant.value.reason == "tenant_mismatch"
    with pytest.raises(ApprovalRequired) as other_tool:
        policy.authorize(
            tenant_id=3, tool="resend_send_email",
            params={"chat_id": 1, "text": "hi"}, grant_id=grant.id,
        )
    assert other_tool.value.reason == "tool_mismatch"


def test_grant_expires(audit):
    clock = Clock()
    policy = ApprovalPolicy(audit=audit, grant_ttl_seconds=60, clock=clock)
    params = {"chat_id": 1, "text": "hi"}
    request = policy.request(tenant_id=3, tool="telegram_send_message", params=params)
    grant = policy.approve(request, approved_by="owner")
    clock.advance(61)
    with pytest.raises(ApprovalRequired) as blocked:
        policy.authorize(tenant_id=3, tool="telegram_send_message", params=params, grant_id=grant.id)
    assert blocked.value.reason == "expired_grant"


def test_unknown_grant_is_refused(policy):
    with pytest.raises(ApprovalRequired) as blocked:
        policy.authorize(
            tenant_id=3, tool="telegram_send_message",
            params={"chat_id": 1, "text": "hi"}, grant_id="grn_does_not_exist",
        )
    assert blocked.value.reason == "unknown_grant"


def test_rejection_grants_nothing(policy, audit):
    request = policy.request(tenant_id=3, tool="telegram_send_message", params={"chat_id": 1, "text": "hi"})
    policy.reject(request, rejected_by="owner", note="not this customer")
    assert audit.last().outcome == "rejected"
    with pytest.raises(ApprovalRequired):
        policy.authorize(tenant_id=3, tool="telegram_send_message", params={"chat_id": 1, "text": "hi"})


def test_a_paid_tool_keeps_its_paid_class(policy):
    params = {"avatar_id": "a", "voice_id": "v", "script": "s"}
    request = policy.request(tenant_id=3, tool="heygen_create_avatar_video", params=params)
    assert request.approval_class == "paid"
    grant = policy.approve(request, approved_by="owner")
    assert grant.approval_class == "paid"


# -- audit hygiene ------------------------------------------------------

def test_audit_rows_never_carry_the_arguments(policy, audit):
    params = {"chat_id": 5551234, "text": "Ravi, 3BHK ka rate 45 lakh hai, call 9876543210"}
    request = policy.request(tenant_id=3, tool="telegram_send_message", params=params)
    policy.approve(request, approved_by="owner")
    with pytest.raises(ApprovalRequired):
        policy.authorize(tenant_id=3, tool="telegram_send_message", params=params)
    trail = "".join(row.as_json() for row in audit.rows())
    assert "9876543210" not in trail
    assert "5551234" not in trail
    assert "3BHK" not in trail
    assert params_digest(params) in trail
    assert all(json.loads(row.as_json())["outcome"] in
               ("allowed", "blocked", "requested", "approved", "rejected") for row in audit.rows())


# -- MCP surface --------------------------------------------------------

def test_tools_list_covers_every_adapter_tool(policy):
    gate = McpToolGate(policy)
    listed = {tool["name"]: tool for tool in gate.tools()}
    assert set(listed) == set(tool_policies())
    for name, entry in listed.items():
        declared = tool_policies()[name]
        assert entry["approval_class"] == declared.approval_class
        assert entry["approval_required"] is (declared.approval_class != "read")
        assert entry["input_schema"] == dict(declared.input_schema)
        assert entry["description"] == declared.description
    assert gate.tools_list() == {"tools": gate.tools()}


def test_mcp_call_runs_a_read_tool(monkeypatch, policy):
    monkeypatch.setenv("SERPER_API_KEY", "fake-key")
    requests = fake_http(monkeypatch, 200, SERPER_OK)
    gate = McpToolGate(policy)
    result = gate.call(tenant_id=9, tool="serper_search", arguments={"query": "flats in indore"})
    assert result.ok and result.provider == "serper" and result.action == "serper_search"
    assert len(requests) == 1


def test_mcp_call_blocks_a_write_tool_before_any_request(monkeypatch, policy, audit):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:test-token")
    requests = fake_http(monkeypatch, 200, {"ok": True, "result": {"message_id": 11}})
    gate = McpToolGate(policy)
    with pytest.raises(ApprovalRequired):
        gate.call(tenant_id=9, tool="telegram_send_message", arguments={"chat_id": 1, "text": "hi"})
    assert requests == []
    assert audit.last().outcome == "blocked"


def test_mcp_call_runs_a_write_tool_with_an_approval(monkeypatch, policy, audit):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:test-token")
    requests = fake_http(monkeypatch, 200, {"ok": True, "result": {"message_id": 11}})
    gate = McpToolGate(policy)
    arguments = {"chat_id": 1, "text": "hi"}
    request = gate.request_approval(tenant_id=9, tool="telegram_send_message", arguments=arguments,
                                    requested_by="agent-1")
    grant = policy.approve(request, approved_by="owner")
    result = gate.call(tenant_id=9, tool="telegram_send_message", arguments=arguments, grant_id=grant.id)
    assert result.ok and result.reference == "11"
    assert len(requests) == 1
    outcomes = [row.outcome for row in audit.rows()]
    assert outcomes == ["requested", "approved", "allowed"]


def test_mcp_call_refuses_unknown_tools_and_bad_arguments(policy):
    gate = McpToolGate(policy)
    with pytest.raises(UnknownTool):
        gate.call(tenant_id=9, tool="not_a_tool", arguments={})
    with pytest.raises(PolicyError, match="object"):
        gate.call(tenant_id=9, tool="serper_search", arguments=["query"])  # type: ignore[arg-type]
