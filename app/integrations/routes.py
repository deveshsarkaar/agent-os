"""GET /api/integrations — read-only catalog and adapter manifests, demo-read allowed."""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from ..security import demo_read_tenant_id
from .adapters.manifest import adapter_manifest, all_manifests
from .catalog import DEPARTMENTS, catalog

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
