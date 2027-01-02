"""Presales API under /api/presales (tenant-scoped).

Enrichment/scoring/routing/reminders (P3 4+7) plus speed-to-lead
enquiries, call attempts, WhatsApp inbound and brochures (P1).
Writes need an authenticated member; P1 reads also accept the demo
tenant in demo mode so the presales screens can render honest
empty/pending states.  No endpoint here places a call or sends a
WhatsApp message: approval only moves a queued item to the provider
interface, which reports ``approved_not_connected`` /
``dispatched: false`` until a real provider is wired in.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from ..db import get_db
from ..leads import Lead
from ..models import User
from ..security import current_user, demo_read_tenant_id, resolve_tenant
from ..visits import service as visits_service
from . import crm, service
from .dashboard import build_sales_dashboard

router = APIRouter(prefix="/api/presales", tags=["presales"])


class EnrichRequest(BaseModel):
    use_gemini: bool = False
    jev_score: Optional[int] = Field(default=None, ge=0, le=100)


class AgentRequest(BaseModel):
    name: str = Field(max_length=200)
    languages: str = Field(default="", max_length=500)
    locations: str = Field(default="", max_length=1000)
    budget_min: Optional[int] = Field(default=None, gt=0)
    budget_max: Optional[int] = Field(default=None, gt=0)
    capacity: int = Field(default=50, ge=1, le=10000)


class ReminderRequest(BaseModel):
    offsets_minutes: List[int] = Field(
        default_factory=lambda: list(service.DEFAULT_REMINDER_OFFSETS))
    channel: str = Field(default="whatsapp", max_length=32)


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
    except crm.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except crm.ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


def _tenant(user: User, db: Session, header: str) -> int:
    return resolve_tenant(user, db, header)


@router.post("/leads/{lead_id}/enrich")
def enrich(lead_id: int, req: EnrichRequest,
           user: User = Depends(current_user),
           db: Session = Depends(get_db),
           x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(service.enrich_lead, db, tenant_id, lead_id,
                 use_gemini=req.use_gemini, jev_score=req.jev_score)


@router.post("/enrich-all")
def enrich_all(req: EnrichRequest,
               limit: int = Query(default=200, ge=1, le=500),
               user: User = Depends(current_user),
               db: Session = Depends(get_db),
               x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(service.enrich_all, db, tenant_id, limit=limit,
                 use_gemini=req.use_gemini)


@router.get("/leads/{lead_id}")
def get_lead_presales(lead_id: int,
                      user: User = Depends(current_user),
                      db: Session = Depends(get_db),
                      x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(service.get_enrichment, db, tenant_id, lead_id)


@router.post("/agents", status_code=201)
def create_agent(req: AgentRequest,
                 user: User = Depends(current_user),
                 db: Session = Depends(get_db),
                 x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    agent = _call(service.create_agent, db, tenant_id, name=req.name,
                  languages=req.languages, locations=req.locations,
                  budget_min=req.budget_min, budget_max=req.budget_max,
                  capacity=req.capacity)
    return service.agent_dict(agent)


@router.get("/agents")
def list_agents(user: User = Depends(current_user),
                db: Session = Depends(get_db),
                x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return {"agents": service.list_agents(db, tenant_id)}


@router.post("/visits/{visit_id}/reminders", status_code=201)
def queue_reminders(visit_id: int, req: ReminderRequest,
                    user: User = Depends(current_user),
                    db: Session = Depends(get_db),
                    x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    reminders = _call(service.queue_visit_reminders, db, tenant_id, visit_id,
                      offsets=req.offsets_minutes, channel=req.channel)
    return {"reminders": reminders, "dispatched": False}


@router.get("/reminders")
def list_reminders(status: Optional[str] = Query(default=None),
                   visit_id: Optional[int] = Query(default=None),
                   user: User = Depends(current_user),
                   db: Session = Depends(get_db),
                   x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return {"reminders": service.list_reminders(
        db, tenant_id, status=status, visit_id=visit_id)}


@router.post("/reminders/{reminder_id}/approve")
def approve_reminder(reminder_id: int,
                     user: User = Depends(current_user),
                     db: Session = Depends(get_db),
                     x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(service.decide_reminder, db, tenant_id, reminder_id,
                 approve=True)


@router.post("/reminders/{reminder_id}/cancel")
def cancel_reminder(reminder_id: int,
                    user: User = Depends(current_user),
                    db: Session = Depends(get_db),
                    x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(service.decide_reminder, db, tenant_id, reminder_id,
                 approve=False)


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


# CRM write-back + sales dashboard (P4 items 8+9)

class ActivityRequest(BaseModel):
    kind: str = Field(max_length=20)
    idempotency_key: str = Field(min_length=1, max_length=160)
    lead_id: Optional[int] = None
    agent_id: Optional[int] = None
    channel: str = Field(default="", max_length=40)
    direction: str = Field(default="", max_length=20)
    outcome: str = Field(default="", max_length=80)
    summary: str = Field(default="", max_length=2000)
    payload: Dict[str, Any] = Field(default_factory=dict)
    occurred_at: Optional[datetime] = None



@router.post("/crm/activities", status_code=201)
def record_activity(req: ActivityRequest,
                    user: User = Depends(current_user),
                    db: Session = Depends(get_db),
                    x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    activity, entry, created = _call(
        crm.record_activity, db, tenant_id, req.kind, req.idempotency_key,
        lead_id=req.lead_id, agent_id=req.agent_id, channel=req.channel,
        direction=req.direction, outcome=req.outcome, summary=req.summary,
        payload=req.payload, occurred_at=req.occurred_at)
    db.commit()
    return {**crm.activity_dict(activity, entry), "created": created}


@router.get("/crm/activities")
def list_activities(lead_id: Optional[int] = Query(default=None),
                    kind: Optional[str] = Query(default=None),
                    limit: int = Query(default=50, ge=1, le=crm.MAX_LIMIT),
                    offset: int = Query(default=0, ge=0),
                    user: User = Depends(current_user),
                    db: Session = Depends(get_db),
                    x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    rows, total = _call(crm.list_activities, db, tenant_id,
                        lead_id=lead_id, kind=kind,
                        limit=limit, offset=offset)
    return {"activities": rows, "total": total,
            "limit": limit, "offset": offset,
            "empty": total == 0}


@router.get("/crm/sync-status")
def sync_status(user: User = Depends(current_user),
                db: Session = Depends(get_db),
                x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    return crm.sync_status(db, tenant_id)


@router.post("/crm/drain")
def drain(user: User = Depends(current_user),
          db: Session = Depends(get_db),
          x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    # No external CRM provider is wired in this package (adapters live in
    # app/integrations/**).  Drain therefore reports not_connected and
    # sends nothing -- never a fake success.
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    result = crm.drain_outbox(db, tenant_id, provider=None)
    db.commit()
    return result


@router.get("/dashboard")
def dashboard(days: int = Query(default=30, ge=1, le=365),
              user: User = Depends(current_user),
              db: Session = Depends(get_db),
              x_tenant_id: str = Header(default="")) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    return build_sales_dashboard(db, tenant_id, days=days)
