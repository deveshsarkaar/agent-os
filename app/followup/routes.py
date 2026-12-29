"""Persistent follow-up tasks under /api/followups.

Tenant-scoped like every real-estate endpoint: another tenant's task,
lead or visit id answers 404.  Creating/completing a task never sends
a message; outbound touches stay behind consent/approval.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import current_user, resolve_tenant
from . import service

router = APIRouter(prefix="/api/followups", tags=["followups"])


class FollowUpCreate(BaseModel):
    lead_id: int
    visit_id: Optional[int] = None
    due_at: datetime
    title: str = Field(default="Follow up", max_length=200)
    note: str = Field(default="", max_length=2000)
    channel: str = Field(default="whatsapp", max_length=20)
    idempotency_key: Optional[str] = Field(default=None, max_length=160)


class FollowUpReschedule(BaseModel):
    due_at: datetime


class FollowUpNote(BaseModel):
    note: str = Field(default="", max_length=2000)


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except service.ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except service.ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("", status_code=201)
def create_followup(req: FollowUpCreate, response: Response,
                    user: User = Depends(current_user),
                    x_tenant_id: str = Header(default=""),
                    db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Create a task; a repeated idempotency key returns the original (200)."""
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    task, created = _call(
        service.create_followup, db, tenant_id, lead_id=req.lead_id,
        visit_id=req.visit_id, due_at=req.due_at, title=req.title,
        note=req.note, channel=req.channel,
        idempotency_key=req.idempotency_key)
    if not created:
        response.status_code = 200
    return {**service.followup_dict(task), "duplicate": not created}


@router.get("")
def list_followups(view: str = Query(default="all"),
                   status: Optional[str] = Query(default=None),
                   lead_id: Optional[int] = Query(default=None),
                   visit_id: Optional[int] = Query(default=None),
                   limit: int = Query(default=100, ge=1, le=service.MAX_LIMIT),
                   offset: int = Query(default=0, ge=0),
                   user: User = Depends(current_user),
                   x_tenant_id: str = Header(default=""),
                   db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    rows, total = _call(
        service.list_followups, db, tenant_id, view=view, status=status,
        lead_id=lead_id, visit_id=visit_id, limit=limit, offset=offset)
    return {"followups": [service.followup_dict(row) for row in rows],
            "total": total, "limit": limit, "offset": offset}


@router.post("/mark-due")
def mark_due(user: User = Depends(current_user),
             x_tenant_id: str = Header(default=""),
             db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Flip this tenant's pending tasks at/past due to ``due`` (no sending)."""
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    tasks = service.mark_due(db, tenant_id)
    return {"marked_due": [service.followup_dict(task) for task in tasks],
            "count": len(tasks)}


@router.get("/{task_id}")
def get_followup(task_id: int,
                 user: User = Depends(current_user),
                 x_tenant_id: str = Header(default=""),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    return service.followup_dict(_call(service.get_followup, db, tenant_id, task_id))


@router.post("/{task_id}/complete")
def complete_followup(task_id: int, req: Optional[FollowUpNote] = None,
                      user: User = Depends(current_user),
                      x_tenant_id: str = Header(default=""),
                      db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    task = _call(service.complete_followup, db, tenant_id, task_id,
                 note=req.note if req else "")
    return service.followup_dict(task)


@router.post("/{task_id}/cancel")
def cancel_followup(task_id: int, req: Optional[FollowUpNote] = None,
                    user: User = Depends(current_user),
                    x_tenant_id: str = Header(default=""),
                    db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    task = _call(service.cancel_followup, db, tenant_id, task_id,
                 note=req.note if req else "")
    return service.followup_dict(task)


@router.post("/{task_id}/reschedule")
def reschedule_followup(task_id: int, req: FollowUpReschedule,
                        user: User = Depends(current_user),
                        x_tenant_id: str = Header(default=""),
                        db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    task = _call(service.reschedule_followup, db, tenant_id, task_id, req.due_at)
    return service.followup_dict(task)
