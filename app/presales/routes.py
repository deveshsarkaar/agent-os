"""Presales API: CRM write-back + sales dashboard (tenant-scoped).

POST /api/presales/crm/activities   record a call/chat/outcome/...
GET  /api/presales/crm/activities   list (lead_id / kind filters)
GET  /api/presales/crm/sync-status  outbox counts, honest connected flag
POST /api/presales/crm/drain        no provider wired here: reports
                                    not_connected, sends nothing
GET  /api/presales/dashboard        visits + pipeline + agent performance

Another tenant's lead/agent id answers 404; a bad kind answers 422.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import current_user, resolve_tenant
from . import crm
from .dashboard import build_sales_dashboard

router = APIRouter(prefix="/api/presales", tags=["presales"])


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


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except crm.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except crm.ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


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
