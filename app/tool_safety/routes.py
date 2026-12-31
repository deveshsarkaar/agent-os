"""MCP registry routes: /api/tool-safety/mcp/...

Authenticated tenant only (``current_tenant_id``, the same pattern as
budgets writes) -- never demo-readable, because the registry is
security policy.  Registering or enabling a server here opens no
connection; it records what a future MCP client may use.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..security import current_tenant_id
from . import mcp_registry as registry
from .schemas import declared_schemas

router = APIRouter(prefix="/api/tool-safety", tags=["tool-safety"])


class RegisterServerRequest(BaseModel):
    key: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    transport: str = Field(max_length=16)
    endpoint: str = Field(default="", max_length=512)


class EnabledRequest(BaseModel):
    enabled: bool


class ToolPermissionRequest(BaseModel):
    tool_name: str = Field(min_length=1, max_length=128)
    agent_id: Optional[int] = None
    requires_approval: bool = False


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except registry.RegistryError as exc:
        status = 404 if str(exc).endswith("_not_found") else 422
        raise HTTPException(status_code=status, detail=str(exc)) from exc


@router.get("/response-schemas")
def response_schemas(tenant_id: int = Depends(current_tenant_id)) -> dict[str, Any]:
    """Declared connector-response contracts (names only, no payloads)."""
    return {"schemas": [{"connector": connector, "action": action}
                         for connector, action in declared_schemas()]}


@router.get("/mcp/servers")
def list_servers(tenant_id: int = Depends(current_tenant_id),
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    servers = registry.list_servers(db, tenant_id=tenant_id)
    return {"servers": [registry.server_dict(server) for server in servers]}


@router.post("/mcp/servers", status_code=201)
def register_server(req: RegisterServerRequest,
                    tenant_id: int = Depends(current_tenant_id),
                    db: Session = Depends(get_db)) -> dict[str, Any]:
    server = _call(registry.register_server, db, tenant_id=tenant_id,
                   key=req.key, name=req.name, transport=req.transport,
                   endpoint=req.endpoint)
    return registry.server_dict(server)


@router.patch("/mcp/servers/{key}")
def set_enabled(key: str, req: EnabledRequest,
                tenant_id: int = Depends(current_tenant_id),
                db: Session = Depends(get_db)) -> dict[str, Any]:
    server = _call(registry.set_server_enabled, db, tenant_id=tenant_id,
                   key=key, enabled=req.enabled)
    return registry.server_dict(server)


@router.get("/mcp/servers/{key}/tools")
def list_tools(key: str, tenant_id: int = Depends(current_tenant_id),
               db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = _call(registry.list_tool_permissions, db, tenant_id=tenant_id,
                 server_key=key)
    return {"tools": [registry.permission_dict(row) for row in rows]}


@router.post("/mcp/servers/{key}/tools", status_code=201)
def add_tool(key: str, req: ToolPermissionRequest,
             tenant_id: int = Depends(current_tenant_id),
             db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _call(registry.add_tool_permission, db, tenant_id=tenant_id,
                server_key=key, tool_name=req.tool_name,
                agent_id=req.agent_id,
                requires_approval=req.requires_approval)
    return registry.permission_dict(row)


@router.delete("/mcp/servers/{key}/tools/{permission_id}", status_code=204)
def remove_tool(key: str, permission_id: int,
                tenant_id: int = Depends(current_tenant_id),
                db: Session = Depends(get_db)):
    _call(registry.remove_tool_permission, db, tenant_id=tenant_id,
          server_key=key, permission_id=permission_id)
