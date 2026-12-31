"""Token endpoint for the browser and phone voice channels.

GET /api/voice/token issues a 15-minute LiveKit JWT (see app.voice.livekit).
Unconfigured deployments answer 503 (checked first, as before).

Optional ``?agent=<id|name>`` (MUSE-VOICE-02): resolves that agent
inside the demo tenant only, adds ``agent {id, name, role, department,
gender, voice}`` to the response, and stamps ``{agent_id, agent_name}``
into the room metadata so the worker answers as that agent.  Unknown
or ambiguous selectors answer 404; a blank selector answers 422.
Without ``agent`` the behaviour is unchanged (Nia broker).

Worker tool records (MUSE-VOICE-03, M-PROD-01): ``POST
/api/voice/visit`` and ``POST /api/voice/handover`` store the call
outcome as real DB rows (see app.voice.records) and answer 201
``{id, ..., agent_id, lead_id, duplicate}``.  Missing or blank
required fields answer 422; extra fields the worker may send are
kept, never rejected.  ``agent_id``/``lead_id`` are attached only
when they belong to the demo tenant; unknown/other-tenant ids are
ignored (stored null), never a crash and never a leak.  A duplicate
booking (explicit ``idempotency_key``, or same phone+project+when)
returns the existing record id with ``duplicate: true``.
"""
from __future__ import annotations

import time
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from ..db import get_db
from . import records
from .livekit import TTL_SECONDS, issue_token, load_config
from .named import (AgentResolutionError, agent_payload, demo_tenant_id,
                    resolve_agent_detailed, room_metadata)
from .worker.health import worker_health

__all__ = ["TTL_SECONDS", "issue_token", "router"]

router = APIRouter(prefix="/api/voice", tags=["voice"])


@router.get("/token")
def token(room: str = "demo", identity: str = "caller",
          agent: Optional[str] = None,
          db: Session = Depends(get_db)) -> Dict[str, Any]:
    config = load_config()
    if not config.configured:
        raise HTTPException(status_code=503, detail="voice channel is not configured")
    payload: Dict[str, Any] = {"url": config.url, "room": room,
                               "expires_in": TTL_SECONDS,
                               "issued_at": int(time.time())}
    metadata: Optional[str] = None
    if agent is not None:
        if not agent.strip():
            raise HTTPException(status_code=422,
                                detail="agent selector is empty")
        tenant_id = demo_tenant_id(db)
        if tenant_id is None:
            raise HTTPException(status_code=404,
                                detail="agent not found: %s" % agent.strip())
        try:
            row, corrected_from = resolve_agent_detailed(db, tenant_id, agent)
        except AgentResolutionError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        payload["agent"] = agent_payload(row)
        if corrected_from:
            # Correction UX (additive): the selector was a slight
            # mishearing; confirm the real name back to the caller.
            payload["agent"]["corrected_from"] = corrected_from
            payload["agent"]["confirmation"] = (
                "Aapne %s kaha, main %s hoon." % (corrected_from, row.name))
        metadata = room_metadata(row, corrected_from)
    payload["token"] = issue_token(config.api_key, config.api_secret,
                                   room, identity, metadata=metadata)
    return payload


def _non_blank(value: Any) -> Any:
    if isinstance(value, str) and not value.strip():
        raise ValueError("must not be blank")
    return value


def _id_value(value: Any) -> Any:
    # bool is an int subclass; True must not become id 1.
    if isinstance(value, bool):
        raise ValueError("id must be an integer or null")
    return value


def _key_value(value: Any) -> Any:
    if isinstance(value, str) and not value.strip():
        raise ValueError("idempotency_key must not be blank")
    return value


class VisitRecord(BaseModel):
    """book_site_visit payload, exactly as the worker posts it."""

    model_config = ConfigDict(extra="allow")

    project: str = Field(min_length=1, max_length=200)
    when: str = Field(min_length=1, max_length=120)
    name: str = Field(default="", max_length=200)
    phone: str = Field(default="", max_length=32)
    agent_id: Optional[int] = None
    lead_id: Optional[int] = None
    idempotency_key: Optional[str] = Field(default=None, max_length=200)

    _check_project = field_validator("project")(_non_blank)
    _check_when = field_validator("when")(_non_blank)
    _check_agent = field_validator("agent_id", mode="before")(_id_value)
    _check_lead = field_validator("lead_id", mode="before")(_id_value)
    _check_key = field_validator("idempotency_key", mode="before")(_key_value)


class HandoverRecord(BaseModel):
    """hand_over payload, exactly as the worker posts it."""

    model_config = ConfigDict(extra="allow")

    reason: str = Field(min_length=1, max_length=1000)
    agent_id: Optional[int] = None
    lead_id: Optional[int] = None
    idempotency_key: Optional[str] = Field(default=None, max_length=200)

    _check_reason = field_validator("reason")(_non_blank)
    _check_agent = field_validator("agent_id", mode="before")(_id_value)
    _check_lead = field_validator("lead_id", mode="before")(_id_value)
    _check_key = field_validator("idempotency_key", mode="before")(_key_value)


def _extra(req: BaseModel) -> Dict[str, Any]:
    return dict(req.model_extra or {})


@router.post("/visit", status_code=201)
def visit(req: VisitRecord,
          db: Session = Depends(get_db)) -> Dict[str, Any]:
    try:
        return records.record_visit(
            db, project=req.project, when=req.when, name=req.name,
            phone=req.phone, agent_id=req.agent_id, lead_id=req.lead_id,
            idempotency_key=req.idempotency_key, extra=_extra(req))
    except records.DemoTenantMissing as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.post("/handover", status_code=201)
def handover(req: HandoverRecord,
             db: Session = Depends(get_db)) -> Dict[str, Any]:
    try:
        return records.record_handover(
            db, reason=req.reason, agent_id=req.agent_id,
            lead_id=req.lead_id, idempotency_key=req.idempotency_key,
            extra=_extra(req))
    except records.DemoTenantMissing as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.get("/worker/health")
def voice_worker_health(probe: str = "full") -> JSONResponse:
    """Worker liveness/readiness (M2); presence booleans only, no secrets.

    ``?probe=live`` always answers 200 while the process is up;
    ``?probe=ready`` answers 503 until LiveKit config is present and
    the voice SDK is importable *in this process* (the API container
    normally has no SDK -- the worker container is the ready one);
    the default full snapshot always answers 200 for dashboards.
    """
    health = worker_health()
    if probe == "live":
        return JSONResponse(status_code=200, content=health["liveness"])
    if probe == "ready":
        ready = health["readiness"]["status"] == "ready"
        return JSONResponse(status_code=200 if ready else 503,
                            content=health["readiness"])
    if probe != "full":
        raise HTTPException(status_code=422,
                            detail="probe must be live, ready or full")
    return JSONResponse(status_code=200, content=health)
