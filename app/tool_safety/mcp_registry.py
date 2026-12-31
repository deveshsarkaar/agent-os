"""MCP server registry and permission model (M3).

This is the tenant-scoped registry of MCP servers a tenant *may* use
and which of their tools each agent may call.  It deliberately does
not connect to any server, spawn any process, or store any credential:
registration records identity and policy only, servers start
disabled, and ``authorize_mcp_tool`` is deny-by-default (unknown or
disabled server, unlisted tool, wrong agent, missing bound approval
all refuse).  Adapter-side MCP manifests are a separate concern
(open PR #141) and are not duplicated here.

Endpoint/command validation refuses credential-bearing values: no URL
userinfo, query strings or fragments, no shell syntax in stdio
commands, and no secret-looking substrings anywhere.  Credentials
belong in the secret store, referenced by id, never in this registry.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlsplit

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String
from sqlalchemy import UniqueConstraint, select
from sqlalchemy.orm import Session

from ..db import Base
from ..models import Agent, AuditEvent
from .allowlist import Decision, check_approval

TRANSPORTS = ("stdio", "http", "sse")
_KEY_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
_TOOL_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,128}$")
_COMMAND_RE = re.compile(r"^[A-Za-z0-9_.\-/]{1,256}$")
_SECRET_HINTS = ("token", "secret", "password", "api_key", "apikey",
                 "authorization", "bearer", "credential", "private_key")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class McpServer(Base):
    __tablename__ = "mcp_servers"
    __table_args__ = (UniqueConstraint("tenant_id", "key",
                                       name="uq_mcp_server_tenant_key"),)
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    key = Column(String(64), nullable=False)
    name = Column(String(200), nullable=False)
    transport = Column(String(16), nullable=False)
    # https URL for http/sse, bare command name/path for stdio.
    # Never carries credentials (validated in register_server).
    endpoint = Column(String(512), nullable=False, default="")
    enabled = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=_now)
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now)


class McpToolPermission(Base):
    """One allowlisted tool on one server, optionally for one agent.

    ``agent_id`` NULL means every agent in the tenant; a row naming an
    agent grants only that agent.  No row, no call.
    """

    __tablename__ = "mcp_tool_permissions"
    __table_args__ = (UniqueConstraint(
        "tenant_id", "server_id", "tool_name", "agent_id",
        name="uq_mcp_tool_permission"),)
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    server_id = Column(Integer, ForeignKey("mcp_servers.id"), nullable=False, index=True)
    tool_name = Column(String(128), nullable=False)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True, index=True)
    requires_approval = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=_now)


class RegistryError(ValueError):
    """Registration/permission input was refused; message is a code."""


def _reject_secret_hints(value: str) -> None:
    lowered = value.lower()
    if any(hint in lowered for hint in _SECRET_HINTS):
        raise RegistryError("credential_like_value_refused")


def _validate_endpoint(transport: str, endpoint: str) -> str:
    endpoint = (endpoint or "").strip()
    _reject_secret_hints(endpoint)
    if transport in ("http", "sse"):
        parsed = urlsplit(endpoint)
        if (parsed.scheme != "https" or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or "\\" in endpoint):
            raise RegistryError("endpoint_must_be_https_without_credentials")
        return endpoint
    # stdio: a bare command name/path only -- no arguments, no shell.
    if not _COMMAND_RE.match(endpoint) or ".." in endpoint.split("/"):
        raise RegistryError("stdio_command_must_be_bare_name_or_path")
    return endpoint


def _audit(db: Session, tenant_id: int, actor: str, action: str,
           target: str) -> None:
    db.add(AuditEvent(tenant_id=tenant_id, actor=actor, action=action,
                      target=target, meta=json.dumps({})))


def server_dict(server: McpServer) -> dict[str, Any]:
    return {"id": server.id, "key": server.key, "name": server.name,
            "transport": server.transport, "endpoint": server.endpoint,
            "enabled": bool(server.enabled)}


def permission_dict(row: McpToolPermission) -> dict[str, Any]:
    return {"id": row.id, "server_id": row.server_id,
            "tool_name": row.tool_name, "agent_id": row.agent_id,
            "requires_approval": bool(row.requires_approval)}


def register_server(db: Session, *, tenant_id: int, key: str, name: str,
                    transport: str, endpoint: str,
                    actor: str = "api") -> McpServer:
    """Register a server for a tenant.  Always starts disabled."""
    if not _KEY_RE.match(key or ""):
        raise RegistryError("invalid_server_key")
    if transport not in TRANSPORTS:
        raise RegistryError("invalid_transport")
    name = (name or "").strip()
    if not name or len(name) > 200:
        raise RegistryError("invalid_server_name")
    _reject_secret_hints(name)
    endpoint = _validate_endpoint(transport, endpoint)
    existing = db.scalar(select(McpServer).where(
        McpServer.tenant_id == tenant_id, McpServer.key == key))
    if existing is not None:
        raise RegistryError("server_key_already_registered")
    server = McpServer(tenant_id=tenant_id, key=key, name=name,
                       transport=transport, endpoint=endpoint, enabled=False)
    db.add(server)
    db.flush()
    _audit(db, tenant_id, actor, "mcp_server.registered", key)
    db.commit()
    db.refresh(server)
    return server


def list_servers(db: Session, *, tenant_id: int) -> list[McpServer]:
    return list(db.scalars(select(McpServer).where(
        McpServer.tenant_id == tenant_id).order_by(McpServer.key)).all())


def get_server(db: Session, *, tenant_id: int, key: str) -> Optional[McpServer]:
    return db.scalar(select(McpServer).where(
        McpServer.tenant_id == tenant_id, McpServer.key == key))


def set_server_enabled(db: Session, *, tenant_id: int, key: str,
                       enabled: bool, actor: str = "api") -> McpServer:
    server = get_server(db, tenant_id=tenant_id, key=key)
    if server is None:
        raise RegistryError("server_not_found")
    server.enabled = bool(enabled)
    _audit(db, tenant_id, actor,
           "mcp_server.enabled" if enabled else "mcp_server.disabled", key)
    db.commit()
    db.refresh(server)
    return server


def add_tool_permission(db: Session, *, tenant_id: int, server_key: str,
                        tool_name: str, agent_id: Optional[int] = None,
                        requires_approval: bool = False,
                        actor: str = "api") -> McpToolPermission:
    server = get_server(db, tenant_id=tenant_id, key=server_key)
    if server is None:
        raise RegistryError("server_not_found")
    if not _TOOL_RE.match(tool_name or ""):
        raise RegistryError("invalid_tool_name")
    if agent_id is not None:
        agent = db.scalar(select(Agent).where(
            Agent.id == agent_id, Agent.tenant_id == tenant_id))
        if agent is None:
            raise RegistryError("agent_not_in_tenant")
    existing = db.scalar(select(McpToolPermission).where(
        McpToolPermission.tenant_id == tenant_id,
        McpToolPermission.server_id == server.id,
        McpToolPermission.tool_name == tool_name,
        McpToolPermission.agent_id == agent_id))
    if existing is not None:
        # Tightening/loosening approval on an existing grant is explicit.
        existing.requires_approval = bool(requires_approval)
        db.commit()
        db.refresh(existing)
        return existing
    row = McpToolPermission(
        tenant_id=tenant_id, server_id=server.id, tool_name=tool_name,
        agent_id=agent_id, requires_approval=bool(requires_approval))
    db.add(row)
    db.flush()
    _audit(db, tenant_id, actor, "mcp_tool_permission.granted",
           f"{server_key}:{tool_name}")
    db.commit()
    db.refresh(row)
    return row


def list_tool_permissions(db: Session, *, tenant_id: int,
                          server_key: str) -> list[McpToolPermission]:
    server = get_server(db, tenant_id=tenant_id, key=server_key)
    if server is None:
        raise RegistryError("server_not_found")
    return list(db.scalars(select(McpToolPermission).where(
        McpToolPermission.tenant_id == tenant_id,
        McpToolPermission.server_id == server.id)
        .order_by(McpToolPermission.tool_name)).all())


def remove_tool_permission(db: Session, *, tenant_id: int, server_key: str,
                           permission_id: int,
                           actor: str = "api") -> None:
    server = get_server(db, tenant_id=tenant_id, key=server_key)
    if server is None:
        raise RegistryError("server_not_found")
    row = db.scalar(select(McpToolPermission).where(
        McpToolPermission.id == permission_id,
        McpToolPermission.tenant_id == tenant_id,
        McpToolPermission.server_id == server.id))
    if row is None:
        raise RegistryError("permission_not_found")
    db.delete(row)
    _audit(db, tenant_id, actor, "mcp_tool_permission.revoked",
           f"{server_key}:{row.tool_name}")
    db.commit()


def authorize_mcp_tool(db: Session, *, tenant_id: int, agent_id: int,
                       server_key: str, tool_name: str,
                       approval_id: Optional[int] = None) -> Decision:
    """Deny-by-default authorisation for one MCP tool call.

    The server must be registered to this tenant and enabled, the
    tool must be allowlisted for this agent (or all agents), and an
    approval-required tool needs a bound approval naming
    tool=server_key, action=tool_name.  This authorises policy only;
    it never opens a connection.
    """
    agent = db.scalar(select(Agent).where(
        Agent.id == agent_id, Agent.tenant_id == tenant_id))
    if agent is None:
        return Decision(False, "agent_not_in_tenant")
    server = get_server(db, tenant_id=tenant_id, key=server_key)
    if server is None:
        return Decision(False, "unknown_mcp_server")
    if not server.enabled:
        return Decision(False, "mcp_server_disabled")
    rows = db.scalars(select(McpToolPermission).where(
        McpToolPermission.tenant_id == tenant_id,
        McpToolPermission.server_id == server.id,
        McpToolPermission.tool_name == tool_name)).all()
    applicable = [row for row in rows
                  if row.agent_id is None or row.agent_id == agent_id]
    if not applicable:
        return Decision(False, "mcp_tool_not_allowlisted")
    if any(row.requires_approval for row in applicable):
        return check_approval(db, tenant_id=tenant_id, agent_id=agent_id,
                              tool_key=server_key, action=tool_name,
                              approval_id=approval_id)
    return Decision(True, "allowed")


__all__ = [
    "McpServer", "McpToolPermission", "RegistryError", "TRANSPORTS",
    "add_tool_permission", "authorize_mcp_tool", "get_server",
    "list_servers", "list_tool_permissions", "permission_dict",
    "register_server", "remove_tool_permission", "server_dict",
    "set_server_enabled",
]
