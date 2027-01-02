"""HTTP surface for speed-to-lead, under /api/speed-to-lead.

Authenticated and tenant-scoped.  Intake accepts a normalized
portal/webhook payload (portal token verification stays with the
#135 adapters / portal intake route); every outbound item it queues
is approval-gated and nothing is sent from here.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..realestate.common import RealEstateError
from ..security import current_user, resolve_tenant
from . import service

router = APIRouter(prefix="/api/speed-to-lead", tags=["speed-to-lead"])


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except RealEstateError as exc:
        raise HTTPException(status_code=exc.status_code,
                            detail=str(exc)) from None


@router.post("/intake", status_code=201)
def intake(body: Dict[str, Any], user: User = Depends(current_user),
           x_tenant_id: str = Header(default=""),
           db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    chain, duplicate = _call(service.intake_lead, db, tenant_id, body)
    return {"chain": service.chain_dict(db, chain), "duplicate": duplicate}


@router.get("/dashboard")
def dashboard(user: User = Depends(current_user),
              x_tenant_id: str = Header(default=""),
              db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    return service.dashboard(db, tenant_id)


@router.get("/{chain_id}")
def get_chain(chain_id: int, user: User = Depends(current_user),
              x_tenant_id: str = Header(default=""),
              db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    service.ensure_schema(db)
    return service.chain_dict(
        db, _call(service._get_chain, db, tenant_id, chain_id))


@router.post("/queue/{item_id}/decide")
def decide(item_id: int, body: Dict[str, Any],
           user: User = Depends(current_user),
           x_tenant_id: str = Header(default=""),
           db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    item = _call(service.decide_item, db, tenant_id, item_id,
                 str(body.get("decision") or ""), user.email)
    return service.item_dict(item)


@router.post("/queue/{item_id}/attempt")
def attempt(item_id: int, body: Dict[str, Any],
            user: User = Depends(current_user),
            x_tenant_id: str = Header(default=""),
            db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    item = _call(service.record_attempt, db, tenant_id, item_id,
                 str(body.get("outcome") or ""),
                 str(body.get("note") or ""))
    return service.item_dict(item)


@router.post("/{chain_id}/visit")
def visit(chain_id: int, body: Dict[str, Any],
          user: User = Depends(current_user),
          x_tenant_id: str = Header(default=""),
          db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    try:
        slot = datetime.fromisoformat(str(body.get("slot_at") or ""))
        property_id = int(body.get("property_id") or 0)
    except (TypeError, ValueError):
        raise HTTPException(status_code=422,
                            detail="property_id and slot_at required")
    return _call(service.book_site_visit, db, tenant_id, chain_id,
                 property_id, slot)
