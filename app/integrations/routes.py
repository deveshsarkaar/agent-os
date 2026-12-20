"""GET /api/integrations — read-only catalog, demo-read allowed."""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query

from ..security import demo_read_tenant_id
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
