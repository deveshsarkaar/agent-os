"""POST /api/leads — validate, store tenant-scoped, enqueue lead_response once per day."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import Base, engine, get_db
from ..models import Tenant, WorkflowRun
from ..security import demo_read_tenant_id
from ..orchestrator import enqueue
from ..workflows import lead_response
from . import Lead
from ..connectors.outreach_routes import router as outreach_router

router = APIRouter(prefix="/api/leads", tags=["leads"])
# M-PROD-08: outreach routes (absolute /api/outreach paths) mount here the
# same way meetings mounts google routes; main.py is outside that fence.
# Clean follow-up: one include_router line in main.py, then delete this.
router.routes.extend(outreach_router.routes)
lead_response.register()


class LeadRequest(BaseModel):
    tenant: str
    name: str
    phone: str
    source: str
    message: str = ""
    budget: Optional[int] = None

    @field_validator("name", "source", "tenant")
    @classmethod
    def non_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("phone")
    @classmethod
    def phone_digits(cls, value: str) -> str:
        digits = re.sub(r"\D", "", value)
        if not 10 <= len(digits) <= 15:
            raise ValueError("phone must be 10-15 digits")
        return digits


@router.post("")
def create_lead(req: LeadRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    Base.metadata.create_all(bind=engine, tables=[Lead.__table__])
    tenant = db.scalar(select(Tenant).where(Tenant.slug == req.tenant))
    if tenant is None:
        raise HTTPException(status_code=404, detail="unknown tenant")
    day = datetime.now(timezone.utc).date().isoformat()
    key = "%d:%s" % (tenant.id, hashlib.sha256(
        ("%s+%s+%s" % (req.phone, req.source, day)).encode()).hexdigest())
    existing = db.scalar(select(WorkflowRun).where(
        WorkflowRun.tenant_id == tenant.id, WorkflowRun.idempotency_key == key))
    if existing is not None:
        lead = db.scalar(select(Lead).where(
            Lead.tenant_id == tenant.id, Lead.phone == req.phone, Lead.source == req.source)
            .order_by(Lead.id.desc()))
        return {"lead_id": lead.id if lead else None, "run_id": existing.id, "duplicate": True}
    lead = Lead(tenant_id=tenant.id, name=req.name, phone=req.phone, source=req.source,
                message=req.message, budget=req.budget)
    db.add(lead)
    db.commit()
    run = enqueue(db, tenant.id, "lead_response",
                  {"lead": {"name": req.name, "phone": req.phone, "source": req.source,
                            "message": req.message, "budget": req.budget}}, key)
    return {"lead_id": lead.id, "run_id": run.id, "duplicate": False}


@router.get("")
def list_leads(limit: int = Query(default=50, ge=1, le=200),
               tenant_id: int = Depends(demo_read_tenant_id),
               db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Own tenant's leads only, newest first (demo tenant in demo mode)."""
    Base.metadata.create_all(bind=engine, tables=[Lead.__table__])
    rows = db.scalars(select(Lead).where(Lead.tenant_id == tenant_id)
                      .order_by(Lead.id.desc()).limit(limit)).all()
    return {"leads": [{"id": r.id, "tenant_id": r.tenant_id, "name": r.name,
                       "phone": r.phone, "source": r.source, "message": r.message,
                       "budget": r.budget,
                       "created_at": r.created_at.isoformat() if r.created_at else None}
                      for r in rows]}
