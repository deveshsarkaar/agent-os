"""Presales nurturing / cold outreach / recycling API (P2 items 3+5+6).

Mounted under /api/presales.  Tenant-scoped exactly like
app.followup.routes: the tenant comes from the authenticated user's
membership (``resolve_tenant``), another tenant's lead/task answers
404, and every endpoint only *queues* approval-gated touches --
nothing here sends a message, places a call, or contacts a customer.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..ops.flow_observability import flow_name, observed_flow
from ..security import current_user, resolve_tenant
from . import planner, service

router = APIRouter(prefix="/api/presales", tags=["presales"])


class NurtureRequest(BaseModel):
    lead_id: int
    start_at: Optional[datetime] = None
    # Recorded preferences the Lead row has no columns for
    # (opted_out, visit_booked, locality, bhk, ...).
    preferences: Dict[str, Any] = Field(default_factory=dict)


class ColdCampaignRequest(BaseModel):
    hook: str
    fresh_reason: str
    channel: str = "whatsapp"
    lead_ids: Optional[List[int]] = None
    preferences: Dict[int, Dict[str, Any]] = Field(default_factory=dict)
    cold_after_days: int = planner.DEFAULT_COLD_AFTER_DAYS
    limit: int = Field(default=100, ge=1, le=500)


class Launch(BaseModel):
    id: Optional[Any] = None
    name: str
    locality: Optional[str] = None
    bhk: Optional[int] = None
    budget_min: Optional[int] = None
    budget_max: Optional[int] = None
    property_type: Optional[str] = None


class RecyclingRequest(BaseModel):
    launch: Launch
    lead_ids: Optional[List[int]] = None
    preferences: Dict[int, Dict[str, Any]] = Field(default_factory=dict)
    cooldown_days: int = planner.DEFAULT_RECYCLE_COOLDOWN_DAYS
    min_score: int = Field(default=40, ge=0, le=100)
    limit: int = Field(default=100, ge=1, le=500)


class DecideRequest(BaseModel):
    decision: str  # approve | reject


def _call(fn, *args, **kwargs):
    # Every presales flow run is logged + metered, and a failure queues
    # a flow_failure alert (app.ops.flow_observability). Nothing here
    # sends; enqueue/decide stay approval-gated queue operations.
    try:
        with observed_flow(flow_name(fn)):
            return fn(*args, **kwargs)
    except service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except service.ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/cadence")
def cadence(user: User = Depends(current_user),
            x_tenant_id: str = Header(default=""),
            db: Session = Depends(get_db)) -> Dict[str, Any]:
    """The 90-day cadence template (day/channel/template/reason)."""
    resolve_tenant(user, db, x_tenant_id)
    return {"cadence_days": planner.CADENCE_DAYS,
            "channels": list(planner.CHANNELS),
            "stop_events": list(planner.STOP_EVENTS),
            "cold_hooks": planner.COLD_HOOKS,
            "touches": planner.CADENCE, "send_mode": "queued_only"}


@router.post("/nurturing/enqueue", status_code=201)
def enqueue_nurturing(req: NurtureRequest,
                      user: User = Depends(current_user),
                      x_tenant_id: str = Header(default=""),
                      db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    return _call(service.enqueue_nurturing, db, tenant_id, req.lead_id,
                 start_at=req.start_at, overrides=req.preferences)


@router.post("/cold-outreach/enqueue", status_code=201)
def enqueue_cold(req: ColdCampaignRequest,
                 user: User = Depends(current_user),
                 x_tenant_id: str = Header(default=""),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    return _call(service.enqueue_cold_campaign, db, tenant_id, req.hook,
                 req.fresh_reason, channel=req.channel,
                 lead_ids=req.lead_ids, preferences=req.preferences,
                 cold_after_days=req.cold_after_days, limit=req.limit)


@router.post("/recycling/enqueue", status_code=201)
def enqueue_recycling(req: RecyclingRequest,
                      user: User = Depends(current_user),
                      x_tenant_id: str = Header(default=""),
                      db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    return _call(service.enqueue_recycling, db, tenant_id,
                 req.launch.model_dump(), lead_ids=req.lead_ids,
                 preferences=req.preferences,
                 cooldown_days=req.cooldown_days, min_score=req.min_score,
                 limit=req.limit)


@router.get("/queue")
def queue(kind: Optional[str] = Query(default=None),
          approval_status: Optional[str] = Query(default=None),
          limit: int = Query(default=100, ge=1, le=500),
          user: User = Depends(current_user),
          x_tenant_id: str = Header(default=""),
          db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    return _call(service.list_queue, db, tenant_id, kind=kind,
                 approval_status=approval_status, limit=limit)


@router.post("/queue/{task_id}/decide")
def decide(task_id: int, req: DecideRequest,
           user: User = Depends(current_user),
           x_tenant_id: str = Header(default=""),
           db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Approve (marker only -- still no send) or reject one queued item."""
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    return _call(service.decide_queue_item, db, tenant_id, task_id,
                 req.decision)
