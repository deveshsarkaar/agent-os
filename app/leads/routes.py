"""Tenant-scoped lead intake. The workflow run is the durable lead record."""

import hashlib
import json
import re
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User, utcnow
from ..orchestrator import enqueue
from ..security import current_user, require_membership, resolve_tenant
from ..workflows.lead_response import validate_payload

router = APIRouter(prefix="/api/leads", tags=["leads"])


class LeadIntake(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    phone: str = Field(min_length=10, max_length=40)
    source: str = Field(min_length=1, max_length=80)
    message: str = Field(min_length=1, max_length=2000)
    consent: Literal[True] = Field(description="The lead agreed to be contacted.")
    name: str = Field(default="", max_length=80)
    city: str = Field(default="", max_length=80)

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, phone: str) -> str:
        if not re.fullmatch(r"\+?[0-9(][0-9 ().-]*", phone):
            raise ValueError("phone must contain digits and optional formatting")
        digits = re.sub(r"[^0-9]", "", phone)
        if not 10 <= len(digits) <= 15:
            raise ValueError("phone must have 10 to 15 digits")
        return ("+" if phone.startswith("+") else "") + digits

    @field_validator("source")
    @classmethod
    def normalize_source(cls, source: str) -> str:
        return source.lower()

    @field_validator("consent", mode="before")
    @classmethod
    def require_consent(cls, consent: object) -> bool:
        if consent is not True:
            raise ValueError("contact consent must be true")
        return True


class LeadAccepted(BaseModel):
    run_id: int


def _tenant_for_intake(
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
    x_tenant_id: str = Header(default=""),
) -> int:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    if x_tenant_id:
        try:
            requested = int(x_tenant_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="bad tenant header") from None
        if tenant_id != requested:
            raise HTTPException(status_code=403, detail="not a member of this tenant")
    # Require real membership even if a platform demo mode supplies a fallback.
    require_membership(db, user, tenant_id)
    return tenant_id


def _idempotency_key(tenant_id: int, phone: str, source: str) -> str:
    day = utcnow().date().isoformat()
    # Namespace by tenant: task keys (unlike workflow keys) are globally unique.
    parts = json.dumps([tenant_id, phone.lstrip("+"), source, day], separators=(",", ":"))
    return "lead_response:" + hashlib.sha256(parts.encode()).hexdigest()


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def submit_lead(
    submission: LeadIntake,
    tenant_id: int = Depends(_tenant_for_intake),
    db: Session = Depends(get_db),
) -> LeadAccepted:
    """Accept a lead for the caller's tenant. Same phone/source on a UTC day returns the same run ID."""
    try:
        lead = validate_payload(submission.model_dump())
    except ValueError:
        raise HTTPException(status_code=422, detail={"code": "invalid_lead"}) from None

    key = _idempotency_key(tenant_id, lead["phone"], lead["source"])
    # enqueue commits the payload and the workflow tasks together. Using the run
    # as the lead record avoids a separate write that could outlive a failed enqueue.
    try:
        run = enqueue(db, tenant_id, "lead_response", {"lead": lead}, key)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=503, detail={"code": "lead_intake_unavailable"}) from None
    if run is None:
        raise HTTPException(status_code=503, detail={"code": "lead_intake_unavailable"})
    return LeadAccepted(run_id=run.id)
