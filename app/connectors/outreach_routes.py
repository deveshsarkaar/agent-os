"""Outreach status/send routes (M-PROD-08).

Mounted through ``app.leads.routes`` (the router ``app.main`` already
includes); this ticket's fence does not allow editing ``app.main``.
Authenticated tenant members only; the tenant comes from memberships,
never from the payload. The demo tenant resolves in demo mode and its
sends are dry-run only (enforced in ``app.connectors.outreach``).
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import current_user, resolve_tenant
from .outreach import (OutreachError, OutreachRouter, channel_status,
                       list_sends)

router = APIRouter(prefix="/api/outreach", tags=["outreach"])


def _tenant(authorization: str = Header(default=""),
            x_tenant_id: str = Header(default=""),
            db: Session = Depends(get_db)) -> int:
    user: User = current_user(authorization, db)
    return resolve_tenant(user, db, x_tenant_id)


def make_router() -> OutreachRouter:
    """Factory so tests can inject a mocked HTTP transport."""
    return OutreachRouter()


class SendRequest(BaseModel):
    channel: str = ""
    recipient: str
    text: str
    subject: str = ""
    template: str = ""
    opt_in: bool = False
    idempotency_key: str = ""


@router.get("/status")
def status(tenant_id: int = Depends(_tenant)) -> Dict[str, Any]:
    return channel_status(tenant_id)


@router.get("/sends")
def sends(limit: int = Query(default=50, ge=1, le=200),
          tenant_id: int = Depends(_tenant),
          db: Session = Depends(get_db)) -> Dict[str, Any]:
    return {"sends": list_sends(db, tenant_id, limit)}


@router.post("/send")
def send(req: SendRequest, tenant_id: int = Depends(_tenant),
         db: Session = Depends(get_db)) -> Any:
    try:
        result = make_router().send(
            db, tenant_id, channel=req.channel, recipient=req.recipient,
            text=req.text, subject=req.subject, template=req.template,
            opt_in=req.opt_in, idempotency_key=req.idempotency_key)
    except OutreachError as exc:
        raise HTTPException(
            status_code=exc.status,
            detail={"code": exc.code, "message": str(exc)}) from exc
    http_status = int(result.pop("http_status", 200))
    if http_status != 200:
        return JSONResponse(status_code=http_status, content=result)
    return result
