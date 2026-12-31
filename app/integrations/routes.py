"""Integration surface: the adapter catalog, the manifests and the MCP endpoint.

The GETs are read-only and demo-read allowed. ``POST /api/integrations/mcp`` is
a write surface: it resolves the authenticated tenant (demo mode may still
resolve the demo tenant, like the other write routes) and it is the only place
a provider tool can actually run. Write and paid tools there need an approval
grant for the exact call.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import bind_tenant, get_db
from ..models import Tenant, User
from ..security import current_user, demo_read_tenant_id, resolve_tenant
from .adapters.manifest import adapter_manifest, all_manifests
from .catalog import DEPARTMENTS, catalog
from .mcp import handle_request

router = APIRouter(prefix="/api/integrations", tags=["integrations"])


@router.get("")
def integrations(department: Optional[str] = Query(default=None),
                 tenant_id: int = Depends(demo_read_tenant_id)
                 ) -> Dict[str, Any]:
    items = catalog(department)
    grouped = {key: [item for item in items if item["department"] == key]
               for key in DEPARTMENTS
               if not department or key == department}
    return {"integrations": items, "departments": grouped,
            "count": len(items)}


@router.get("/manifests")
def integration_manifests(tenant_id: int = Depends(demo_read_tenant_id)
                          ) -> Dict[str, Any]:
    """Machine-readable manifests for the provider adapters this server ships."""
    manifests = all_manifests()
    return {"manifests": manifests, "count": len(manifests)}


@router.get("/manifests/{key}")
def integration_manifest(key: str, tenant_id: int = Depends(demo_read_tenant_id)
                         ) -> Dict[str, Any]:
    manifest = adapter_manifest(key)
    if manifest is None:
        raise HTTPException(status_code=404, detail="unknown integration")
    return {"manifest": manifest}


def _tenant(authorization: str = Header(default=""),
            x_tenant_id: str = Header(default=""),
            db: Session = Depends(get_db)) -> int:
    """Authenticated tenant for the MCP endpoint; the GETs keep demo-read."""
    if authorization.startswith("Bearer "):
        user: User = current_user(authorization, db)
        return resolve_tenant(user, db, x_tenant_id)
    if authorization:
        raise HTTPException(status_code=401, detail="invalid authorization")
    if not settings.demo_mode:
        raise HTTPException(status_code=401, detail="missing bearer token")
    row = db.scalar(select(Tenant).where(Tenant.slug == settings.demo_tenant_slug))
    if row is None:
        raise HTTPException(status_code=404, detail="demo tenant not found")
    return bind_tenant(db, row.id)


@router.post("/mcp")
def mcp(payload: Any = Body(...), tenant_id: int = Depends(_tenant)) -> Response:
    """One JSON-RPC 2.0 request or batch. A notification answers 204."""
    answer = handle_request(payload, tenant_id=tenant_id)
    if answer is None:
        return Response(status_code=204)
    return JSONResponse(answer)
