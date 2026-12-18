"""POST /api/tenants — onboard a tenant from an industry pack."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends
from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import current_tenant_id, current_user, demo_read_tenant_id
from .service import create_tenant, switch_pack, tenant_me

router = APIRouter(prefix="/api/tenants", tags=["tenants"])


class TenantRequest(BaseModel):
    name: str
    pack_key: str

    @field_validator("name", "pack_key")
    @classmethod
    def non_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value


@router.post("")
def onboard(req: TenantRequest, user: User = Depends(current_user),
            db: Session = Depends(get_db)) -> Dict[str, Any]:
    return create_tenant(db, user, req.name, req.pack_key)


class PackSwitchRequest(BaseModel):
    pack_key: str

    @field_validator("pack_key")
    @classmethod
    def non_empty_pack(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value


@router.get("/me")
def me(tenant_id: int = Depends(demo_read_tenant_id),
       db: Session = Depends(get_db)) -> Dict[str, Any]:
    return tenant_me(db, tenant_id)


@router.patch("/me/pack")
def switch(req: PackSwitchRequest,
           tenant_id: int = Depends(current_tenant_id),
           db: Session = Depends(get_db)) -> Dict[str, Any]:
    return switch_pack(db, tenant_id, req.pack_key)
