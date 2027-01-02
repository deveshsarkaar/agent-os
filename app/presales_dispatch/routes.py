"""24x7 presales scheduler API under /api/presales/scheduler.

Tenant-scoped like app.presales_nurturing.routes. A tick only queues,
defers, cancels stopped items and queues the owner digest -- it never
sends a message, places a call, or contacts a customer.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..presales_nurturing import planner
from ..security import current_user, resolve_tenant
from . import service
from .windows import WindowConfig

router = APIRouter(prefix="/api/presales/scheduler", tags=["presales"])


class TickRequest(BaseModel):
    now: Optional[datetime] = None
    timezone: str = "Asia/Kolkata"
    call_start_hour: int = Field(default=9, ge=0, le=23)
    call_end_hour: int = Field(default=21, ge=1, le=24)
    message_start_hour: int = Field(default=9, ge=0, le=23)
    message_end_hour: int = Field(default=21, ge=1, le=24)
    digest_hour: int = Field(default=20, ge=0, le=23)
    max_attempts: int = Field(default=planner.DEFAULT_MAX_ATTEMPTS, ge=1)
    preferences: Dict[int, Dict[str, Any]] = Field(default_factory=dict)


@router.post("/tick")
def tick(req: TickRequest, user: User = Depends(current_user),
         x_tenant_id: str = Header(default=""),
         db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    config = WindowConfig(
        tz_name=req.timezone, call_start_hour=req.call_start_hour,
        call_end_hour=req.call_end_hour,
        message_start_hour=req.message_start_hour,
        message_end_hour=req.message_end_hour,
        digest_hour=req.digest_hour)
    return service.run_tick(db, tenant_id, now=req.now, config=config,
                            max_attempts=req.max_attempts,
                            preferences=req.preferences)


@router.get("/run-log")
def run_log(user: User = Depends(current_user),
            x_tenant_id: str = Header(default=""),
            db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    return service.list_run_log(db, tenant_id)


@router.get("/owner-digest")
def owner_digest(user: User = Depends(current_user),
                 x_tenant_id: str = Header(default=""),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Latest queued (never sent) owner digest, or honest empty state."""
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    return service.latest_digest(db, tenant_id)
