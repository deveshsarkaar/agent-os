"""GET /api/packs — industry pack catalogue (demo-readable in demo mode)."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from ..models import User
from ..security import current_user, demo_read_tenant_id
from . import PackError, list_packs, load_pack

router = APIRouter(prefix="/api/packs", tags=["packs"])


@router.get("")
def packs(tenant_id: int = Depends(demo_read_tenant_id)) -> Dict[str, Any]:
    rows = []
    for key in list_packs():
        pack = load_pack(key)
        rows.append({"key": pack["key"], "name": pack["name"],
                     "version": pack["version"],
                     "departments": len(pack["departments"])})
    return {"packs": rows}


@router.get("/{key}")
def pack_detail(key: str, user: User = Depends(current_user)) -> Dict[str, Any]:
    if key not in list_packs():
        raise HTTPException(status_code=404, detail="unknown pack")
    try:
        return load_pack(key)
    except PackError:
        raise HTTPException(status_code=404, detail="unknown pack")
