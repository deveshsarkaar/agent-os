"""POST /api/tenants — onboard a tenant from an industry pack."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends
from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import current_user
from .service import create_tenant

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
