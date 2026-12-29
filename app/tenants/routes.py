"""Tenant routes: create, me, pack switch, onboarding activation.

POST /api/tenants/me/onboarding/activate is the wizard Activate step
(M-PROD-06). It lives on this already-mounted router, so app/main.py
needs no new include_router. The payload is exactly what the web and
web-next wizards build in buildActivationPayload(), plus an optional
explicit pack_key (which wins over the industry slug). Auth is the
normal write path (current_tenant_id): bearer required, tenant resolved
from the caller's own memberships, demo-read never used for this write.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import current_tenant_id, current_user, demo_read_tenant_id
from .service import activate_onboarding, create_tenant, switch_pack, tenant_me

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


class ActivationRequest(BaseModel):
    """Wizard Activate payload; only organization_name is compulsory.
    Everything else is optional: with no pack_key/industry the pack
    defaults to the tenant's existing pack, else real_estate."""

    organization_name: str = Field(min_length=1, max_length=200)
    pack_key: Optional[str] = Field(default=None, max_length=80)
    industry: Optional[str] = Field(default=None, max_length=80)
    custom_industry_name: Optional[str] = Field(default=None, max_length=200)
    brand_name: Optional[str] = Field(default=None, max_length=200)
    whatsapp_number: Optional[str] = Field(default=None, max_length=32)
    category: Optional[str] = Field(default=None, max_length=120)
    activities: List[str] = Field(default_factory=list, max_length=50)
    tools: List[str] = Field(default_factory=list, max_length=50)
    team_size: Optional[int] = Field(default=None, ge=1, le=100000)
    broker_count: Optional[int] = Field(default=None, ge=1, le=100000)
    defaults_used: Optional[Dict[str, Any]] = None
    # Optional echo of the tenant the client thinks it is activating; a
    # value naming any other tenant is denied, never honoured.
    tenant_id: Optional[int] = None

    @field_validator("organization_name")
    @classmethod
    def org_non_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("organization_name must not be empty")
        return value

    @field_validator("pack_key", "industry", "custom_industry_name",
                     "brand_name", "category", mode="before")
    @classmethod
    def strip_optional(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("whatsapp_number", mode="before")
    @classmethod
    def valid_whatsapp(cls, value: Any) -> Any:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("whatsapp_number must be a string")
        value = value.strip()
        if not value:
            return None
        if not re.fullmatch(r"\+?[0-9 ()\-]{7,20}", value):
            raise ValueError("whatsapp_number is not a valid phone number")
        return value

    @field_validator("activities", "tools")
    @classmethod
    def clean_list(cls, value: List[str]) -> List[str]:
        cleaned = [item.strip()[:120] for item in value if item.strip()]
        return cleaned


@router.post("/me/onboarding/activate")
def activate(req: ActivationRequest,
             tenant_id: int = Depends(current_tenant_id),
             db: Session = Depends(get_db)) -> Dict[str, Any]:
    return activate_onboarding(db, tenant_id, req.model_dump())
