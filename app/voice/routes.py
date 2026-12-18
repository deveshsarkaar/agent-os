"""Token endpoint for the browser and phone voice channels.

GET /api/voice/token issues a 15-minute LiveKit JWT (see app.voice.livekit).
Unconfigured deployments answer 503.
"""
from __future__ import annotations

import time
from typing import Any, Dict

from fastapi import APIRouter, HTTPException

from .livekit import TTL_SECONDS, issue_token, load_config

__all__ = ["TTL_SECONDS", "issue_token", "router"]

router = APIRouter(prefix="/api/voice", tags=["voice"])


@router.get("/token")
def token(room: str = "demo", identity: str = "caller") -> Dict[str, Any]:
    config = load_config()
    if not config.configured:
        raise HTTPException(status_code=503, detail="voice channel is not configured")
    return {"url": config.url, "room": room,
            "token": issue_token(config.api_key, config.api_secret, room, identity),
            "expires_in": TTL_SECONDS, "issued_at": int(time.time())}
