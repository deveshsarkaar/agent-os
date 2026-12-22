"""Token endpoint for the browser and phone voice channels.

GET /api/voice/token issues a 15-minute LiveKit JWT (see app.voice.livekit).
Unconfigured deployments answer 503 (checked first, as before).

Optional ``?agent=<id|name>`` (MUSE-VOICE-02): resolves that agent
inside the demo tenant only, adds ``agent {id, name, role, department,
gender, voice}`` to the response, and stamps ``{agent_id, agent_name}``
into the room metadata so the worker answers as that agent.  Unknown
or ambiguous selectors answer 404; a blank selector answers 422.
Without ``agent`` the behaviour is unchanged (Nia broker).
"""
from __future__ import annotations

import time
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from .livekit import TTL_SECONDS, issue_token, load_config
from .named import (AgentResolutionError, agent_payload, demo_tenant_id,
                    resolve_agent, room_metadata)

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
            row = resolve_agent(db, tenant_id, agent)
        except AgentResolutionError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        payload["agent"] = agent_payload(row)
        metadata = room_metadata(row)
    payload["token"] = issue_token(config.api_key, config.api_secret,
                                   room, identity, metadata=metadata)
    return payload
