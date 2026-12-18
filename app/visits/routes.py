"""POST/GET /api/visits — tenant-scoped site-visit booking."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import current_user, resolve_tenant
from . import service

router = APIRouter(prefix="/api/visits", tags=["visits"])


class VisitRequest(BaseModel):
    lead_id: int
    property_id: int
    slot_at: datetime


@router.post("", status_code=201)
def book(
    req: VisitRequest,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    x_tenant_id: str = Header(default=""),
) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    try:
        visit = service.book_visit(db, tenant_id, req.lead_id, req.property_id, req.slot_at)
    except service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except service.PastSlotError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except service.ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return service.visit_dict(visit)


@router.get("")
def list_for_day(
    day: date = Query(...),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    x_tenant_id: str = Header(default=""),
) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    visits = service.list_visits(db, tenant_id, day)
    return {"visits": [service.visit_dict(visit) for visit in visits]}
