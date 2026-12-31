"""Presales intelligence API (P3 items 4+7) under /api/presales.

Authenticated, tenant-scoped. Enrichment/scoring/routing are reads
over the lead's own data; reminders are queued behind approval and
are never dispatched by this API (``dispatched: false`` always).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import current_user, resolve_tenant
from . import service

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


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except service.ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except service.ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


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
