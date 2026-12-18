"""WhatsApp Cloud API webhook: verify, check signature, turn texts into leads.

Tenant resolution: WHATSAPP_TENANT_SLUG env names the tenant that owns the
WhatsApp number. Unknown/unset tenant still returns 200 (Meta retries on
non-200) but creates nothing.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import Base, engine, get_db
from ..leads import Lead
from ..models import Tenant, WorkflowRun
from ..orchestrator import enqueue
from ..workflows import lead_response

router = APIRouter(prefix="/api/webhooks/whatsapp", tags=["webhooks"])
lead_response.register()


@router.get("")
def verify(hub_mode: str = Query(default="", alias="hub.mode"),
           hub_verify_token: str = Query(default="", alias="hub.verify_token"),
           hub_challenge: str = Query(default="", alias="hub.challenge")):
    expected = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
    if hub_mode == "subscribe" and expected and hmac.compare_digest(hub_verify_token, expected):
        return PlainTextResponse(hub_challenge)
    raise HTTPException(status_code=403, detail="verification failed")


def _valid_signature(raw: bytes, header: str) -> bool:
    secret = os.environ.get("WHATSAPP_APP_SECRET", "")
    if not secret:
        raise HTTPException(status_code=503, detail="webhook secret not configured")
    expected = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return bool(header) and hmac.compare_digest(header, expected)


def _messages(payload: Dict[str, Any]):
    for entry in payload.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name", "")
                     for c in value.get("contacts", []) or []}
            for msg in value.get("messages", []) or []:
                if msg.get("type") == "text":
                    yield msg.get("from", ""), (msg.get("text") or {}).get("body", ""), \
                        names.get(msg.get("from", ""), "")


@router.post("")
async def receive(request: Request, db: Session = Depends(get_db),
                  x_hub_signature_256: str = Header(default="")) -> Dict[str, Any]:
    raw = await request.body()
    if not _valid_signature(raw, x_hub_signature_256):
        raise HTTPException(status_code=403, detail="bad signature")
    try:
        payload = await request.json()
    except Exception:
        return {"status": "ok", "processed": 0}
    slug = os.environ.get("WHATSAPP_TENANT_SLUG", "")
    tenant = db.scalar(select(Tenant).where(Tenant.slug == slug)) if slug else None
    if tenant is None:
        return {"status": "ok", "processed": 0}
    Base.metadata.create_all(bind=engine, tables=[Lead.__table__])
    day = datetime.now(timezone.utc).date().isoformat()
    processed = 0
    for phone_raw, text, name in _messages(payload):
        phone = re.sub(r"\D", "", phone_raw or "")
        if not 10 <= len(phone) <= 15:
            continue
        key = "%d:%s" % (tenant.id, hashlib.sha256(
            ("%s+%s+%s" % (phone, "whatsapp", day)).encode()).hexdigest())
        existing = db.scalar(select(WorkflowRun).where(
            WorkflowRun.tenant_id == tenant.id, WorkflowRun.idempotency_key == key))
        if existing is not None:
            processed += 1
            continue
        lead = db.scalar(select(Lead).where(
            Lead.tenant_id == tenant.id, Lead.phone == phone, Lead.source == "whatsapp")
            .order_by(Lead.id.desc()))
        if lead is None:
            lead = Lead(tenant_id=tenant.id, name=name or "WhatsApp Lead", phone=phone,
                        source="whatsapp", message=text)
            db.add(lead)
            db.commit()
        enqueue(db, tenant.id, "lead_response",
                {"lead": {"name": lead.name, "phone": phone, "source": "whatsapp",
                          "message": text, "budget": lead.budget}}, key)
        processed += 1
    return {"status": "ok", "processed": processed}
