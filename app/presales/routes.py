"""Presales API under /api/presales (tenant-scoped).

Writes need an authenticated member (same pattern as /api/visits);
reads also accept the demo tenant in demo mode so the presales
screens can render honest empty/pending states.  No endpoint here
places a call or sends a WhatsApp message: approval only moves a
queued item to the provider interface, which reports
``approved_not_connected`` until a real provider is wired in.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session

from ..db import get_db
from ..leads import Lead
from ..models import User
from ..security import current_user, demo_read_tenant_id, resolve_tenant
from ..visits import service as visits_service
from . import service

router = APIRouter(prefix="/api/presales", tags=["presales"])


class EnquiryRequest(BaseModel):
    lead_id: int
    language: Optional[str] = None
    message: str = ""
    enquiry_at: Optional[datetime] = None
    sla_target_seconds: int = service.SLA_TARGET_SECONDS


class NewEnquiryRequest(BaseModel):
    """A brand-new enquiry: creates the lead and queues attempt #1."""

    name: str
    phone: str
    source: str
    message: str = ""
    budget: Optional[int] = None
    language: Optional[str] = None
    sla_target_seconds: int = service.SLA_TARGET_SECONDS

    @field_validator("name", "source")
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


class DecisionRequest(BaseModel):
    decision: str  # approve | reject


class OutcomeRequest(BaseModel):
    outcome: str  # answered | no_answer | busy | failed
    detail: str = ""


class WhatsAppInboundRequest(BaseModel):
    lead_id: int
    text: str
    property_id: Optional[int] = None
    slot_at: Optional[datetime] = None
    language: Optional[str] = None


class BrochureRequest(BaseModel):
    title: str
    asset_ref: str
    property_id: Optional[int] = None
    language: Optional[str] = None


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except visits_service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except service.ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except (visits_service.PastSlotError,
            visits_service.ValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except (service.ConflictError,
            visits_service.ConflictError,
            visits_service.InvalidTransitionError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


def _tenant(user: User, db: Session, header: str) -> int:
    return resolve_tenant(user, db, header)


@router.post("/enquiries", status_code=201)
def new_enquiry_for_lead(req: EnquiryRequest,
                         user: User = Depends(current_user),
                         db: Session = Depends(get_db),
                         x_tenant_id: str = Header(default="")
                         ) -> Dict[str, Any]:
    """Queue speed-to-lead attempt #1 for an existing lead."""
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(service.on_new_enquiry, db, tenant_id, req.lead_id,
                 language=req.language, message=req.message,
                 enquiry_at=req.enquiry_at,
                 sla_target_seconds=req.sla_target_seconds)


@router.post("/enquiries/new", status_code=201)
def new_enquiry(req: NewEnquiryRequest,
                user: User = Depends(current_user),
                db: Session = Depends(get_db),
                x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    """Create a lead from a fresh enquiry and queue attempt #1 now."""
    tenant_id = _tenant(user, db, x_tenant_id)
    service.ensure_tables(db.get_bind())
    lead = Lead(tenant_id=tenant_id, name=req.name, phone=req.phone,
                source=req.source, message=req.message, budget=req.budget)
    db.add(lead)
    db.commit()
    attempt = _call(service.on_new_enquiry, db, tenant_id, lead.id,
                    language=req.language, message=req.message,
                    sla_target_seconds=req.sla_target_seconds)
    return {"lead_id": lead.id, "attempt": attempt}


@router.get("/speed-to-lead")
def speed_to_lead(limit: int = Query(default=50, ge=1, le=200),
                  tenant_id: int = Depends(demo_read_tenant_id),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    return service.speed_to_lead_status(db, tenant_id, limit=limit)


@router.get("/attempts")
def list_attempts(lead_id: Optional[int] = None,
                  status: Optional[str] = None,
                  limit: int = Query(default=50, ge=1, le=200),
                  tenant_id: int = Depends(demo_read_tenant_id),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    return {"attempts": service.list_attempts(
        db, tenant_id, lead_id=lead_id, status=status, limit=limit)}


@router.post("/attempts/{attempt_id}/decide")
def decide_attempt(attempt_id: int, req: DecisionRequest,
                   user: User = Depends(current_user),
                   db: Session = Depends(get_db),
                   x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(service.decide_attempt, db, tenant_id, attempt_id,
                 req.decision, str(user.id))


@router.post("/attempts/{attempt_id}/outcome")
def attempt_outcome(attempt_id: int, req: OutcomeRequest,
                    user: User = Depends(current_user),
                    db: Session = Depends(get_db),
                    x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(service.record_attempt_outcome, db, tenant_id,
                 attempt_id, req.outcome, detail=req.detail)


@router.post("/whatsapp/inbound")
def whatsapp_inbound(req: WhatsAppInboundRequest,
                     user: User = Depends(current_user),
                     db: Session = Depends(get_db),
                     x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    """One inbound buyer WhatsApp message -> queued reply/actions."""
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(service.whatsapp_inbound, db, tenant_id, req.lead_id,
                 req.text, property_id=req.property_id,
                 slot_at=req.slot_at, language=req.language)


@router.get("/outbound")
def list_outbound(lead_id: Optional[int] = None,
                  status: Optional[str] = None,
                  kind: Optional[str] = None,
                  limit: int = Query(default=50, ge=1, le=200),
                  tenant_id: int = Depends(demo_read_tenant_id),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    return {"items": service.list_outbound(
        db, tenant_id, lead_id=lead_id, status=status, kind=kind,
        limit=limit)}


@router.post("/outbound/{item_id}/decide")
def decide_outbound(item_id: int, req: DecisionRequest,
                    user: User = Depends(current_user),
                    db: Session = Depends(get_db),
                    x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(service.decide_outbound, db, tenant_id, item_id,
                 req.decision, str(user.id))


@router.post("/brochures", status_code=201)
def register_brochure(req: BrochureRequest,
                      user: User = Depends(current_user),
                      db: Session = Depends(get_db),
                      x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(service.register_brochure, db, tenant_id, req.title,
                 req.asset_ref, property_id=req.property_id,
                 language=req.language)


@router.get("/brochures")
def list_brochures(property_id: Optional[int] = None,
                   tenant_id: int = Depends(demo_read_tenant_id),
                   db: Session = Depends(get_db)) -> Dict[str, Any]:
    return {"brochures": service.list_brochures(
        db, tenant_id, property_id=property_id)}
