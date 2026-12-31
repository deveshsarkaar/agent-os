"""M3: MCP server registry + permission model (policy only, no live
connections, no stored credentials)."""
import uuid

import pytest

from app.tool_safety import mcp_registry as registry
from tool_safety_helpers import make_session, seed_approval, seed_tenant_agent


def _register(db, tenant_id, key="crm-mcp", **kwargs):
    kwargs.setdefault("name", "CRM MCP")
    kwargs.setdefault("transport", "http")
    kwargs.setdefault("endpoint", "https://mcp.example.com/crm")
    return registry.register_server(db, tenant_id=tenant_id, key=key, **kwargs)


def test_register_starts_disabled_and_lists_per_tenant():
    db = make_session()
    tenant, _ = seed_tenant_agent(db)
    other, _ = seed_tenant_agent(db)
    server = _register(db, tenant.id)
    assert server.enabled is False
    assert [s.key for s in registry.list_servers(db, tenant_id=tenant.id)] == ["crm-mcp"]
    assert registry.list_servers(db, tenant_id=other.id) == []
    with pytest.raises(registry.RegistryError):
        _register(db, tenant.id)  # duplicate key in same tenant
    _register(db, other.id)  # same key in another tenant is fine


@pytest.mark.parametrize("transport,endpoint", [
    ("http", "http://mcp.example.com/crm"),                # not https
    ("http", "https://user:pass@mcp.example.com/crm"),    # userinfo
    ("http", "https://mcp.example.com/crm?api_key=abc"),  # query credential
    ("sse", "https://mcp.example.com/crm#fragment"),
    ("stdio", "npx -y some-server"),                      # arguments/shell
    ("stdio", "server; rm -rf /"),                        # shell syntax
    ("stdio", "../outside/server"),                       # traversal
    ("carrier-pigeon", "https://mcp.example.com"),
])
def test_credential_bearing_or_unsafe_endpoints_refused(transport, endpoint):
    db = make_session()
    tenant, _ = seed_tenant_agent(db)
    with pytest.raises(registry.RegistryError):
        _register(db, tenant.id, transport=transport, endpoint=endpoint)


def test_stdio_bare_command_accepted_but_still_disabled():
    db = make_session()
    tenant, agent = seed_tenant_agent(db)
    server = _register(db, tenant.id, key="local-tools", transport="stdio",
                       endpoint="crm-mcp-server")
    assert server.enabled is False
    decision = registry.authorize_mcp_tool(
        db, tenant_id=tenant.id, agent_id=agent.id,
        server_key="local-tools", tool_name="lookup")
    assert not decision.allowed
    assert decision.reason == "mcp_server_disabled"


def test_authorize_is_deny_by_default_at_every_layer():
    db = make_session()
    tenant, agent = seed_tenant_agent(db)
    _, other_agent = seed_tenant_agent(db)
    _register(db, tenant.id)

    def authorize(**overrides):
        kwargs = dict(tenant_id=tenant.id, agent_id=agent.id,
                      server_key="crm-mcp", tool_name="lead.lookup")
        kwargs.update(overrides)
        return registry.authorize_mcp_tool(db, **kwargs)

    assert authorize(server_key="nope").reason == "unknown_mcp_server"
    assert authorize(agent_id=other_agent.id).reason == "agent_not_in_tenant"
    assert authorize().reason == "mcp_server_disabled"

    registry.set_server_enabled(db, tenant_id=tenant.id, key="crm-mcp",
                                enabled=True)
    assert authorize().reason == "mcp_tool_not_allowlisted"

    # Agent-scoped grant: only that agent.
    registry.add_tool_permission(db, tenant_id=tenant.id,
                                 server_key="crm-mcp",
                                 tool_name="lead.lookup",
                                 agent_id=agent.id)
    assert authorize().allowed

    registry.set_server_enabled(db, tenant_id=tenant.id, key="crm-mcp",
                                enabled=False)
    assert authorize().reason == "mcp_server_disabled"


def test_approval_required_mcp_tool_needs_bound_approval():
    db = make_session()
    tenant, agent = seed_tenant_agent(db)
    _register(db, tenant.id)
    registry.set_server_enabled(db, tenant_id=tenant.id, key="crm-mcp",
                                enabled=True)
    registry.add_tool_permission(db, tenant_id=tenant.id,
                                 server_key="crm-mcp", tool_name="lead.delete",
                                 requires_approval=True)  # all agents
    decision = registry.authorize_mcp_tool(
        db, tenant_id=tenant.id, agent_id=agent.id, server_key="crm-mcp",
        tool_name="lead.delete")
    assert decision.reason == "approval_required"
    approval = seed_approval(db, tenant.id, tool="crm-mcp",
                             action="lead.delete", agent_id=agent.id)
    decision = registry.authorize_mcp_tool(
        db, tenant_id=tenant.id, agent_id=agent.id, server_key="crm-mcp",
        tool_name="lead.delete", approval_id=approval.id)
    assert decision.allowed


def test_permission_revoke_and_cross_tenant_isolation():
    db = make_session()
    tenant, agent = seed_tenant_agent(db)
    other, _ = seed_tenant_agent(db)
    _register(db, tenant.id)
    row = registry.add_tool_permission(db, tenant_id=tenant.id,
                                       server_key="crm-mcp",
                                       tool_name="lead.lookup")
    with pytest.raises(registry.RegistryError):
        registry.list_tool_permissions(db, tenant_id=other.id,
                                       server_key="crm-mcp")
    with pytest.raises(registry.RegistryError):
        registry.remove_tool_permission(db, tenant_id=other.id,
                                        server_key="crm-mcp",
                                        permission_id=row.id)
    registry.remove_tool_permission(db, tenant_id=tenant.id,
                                    server_key="crm-mcp", permission_id=row.id)
    assert registry.list_tool_permissions(
        db, tenant_id=tenant.id, server_key="crm-mcp") == []
    assert agent.id  # seeded agent exists; grant was tenant-wide


# ------------------------------------------------------------------ routes

def _auth(client):
    email = "mcp-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": "MCP Co",
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": "Bearer " + resp.json()["token"]}


def test_mcp_registry_routes_require_auth_and_scope_to_tenant(client):
    assert client.get("/api/tool-safety/mcp/servers").status_code == 401
    headers_a, headers_b = _auth(client), _auth(client)

    resp = client.post("/api/tool-safety/mcp/servers", headers=headers_a,
                       json={"key": "crm-mcp", "name": "CRM MCP",
                             "transport": "http",
                             "endpoint": "https://mcp.example.com/crm"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["enabled"] is False

    resp = client.post("/api/tool-safety/mcp/servers", headers=headers_a,
                       json={"key": "bad", "name": "Bad", "transport": "http",
                             "endpoint": "https://mcp.example.com/?token=x"})
    assert resp.status_code == 422

    mine = client.get("/api/tool-safety/mcp/servers", headers=headers_a)
    assert [s["key"] for s in mine.json()["servers"]] == ["crm-mcp"]
    theirs = client.get("/api/tool-safety/mcp/servers", headers=headers_b)
    assert theirs.json()["servers"] == []

    # Another tenant cannot enable or extend my server.
    assert client.patch("/api/tool-safety/mcp/servers/crm-mcp",
                        headers=headers_b,
                        json={"enabled": True}).status_code == 404
    assert client.post("/api/tool-safety/mcp/servers/crm-mcp/tools",
                       headers=headers_b,
                       json={"tool_name": "lead.lookup"}).status_code == 404

    resp = client.post("/api/tool-safety/mcp/servers/crm-mcp/tools",
                       headers=headers_a,
                       json={"tool_name": "lead.lookup",
                             "requires_approval": True})
    assert resp.status_code == 201, resp.text
    permission_id = resp.json()["id"]
    resp = client.patch("/api/tool-safety/mcp/servers/crm-mcp",
                        headers=headers_a, json={"enabled": True})
    assert resp.json()["enabled"] is True
    tools = client.get("/api/tool-safety/mcp/servers/crm-mcp/tools",
                       headers=headers_a).json()["tools"]
    assert [(t["tool_name"], t["requires_approval"]) for t in tools] == [
        ("lead.lookup", True)]
    assert client.delete(
        f"/api/tool-safety/mcp/servers/crm-mcp/tools/{permission_id}",
        headers=headers_a).status_code == 204

    schemas = client.get("/api/tool-safety/response-schemas",
                         headers=headers_a)
    assert schemas.status_code == 200
    assert {"connector": "whatsapp", "action": "message.send"} in (
        schemas.json()["schemas"])
