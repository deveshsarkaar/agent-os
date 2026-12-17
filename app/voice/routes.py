"""Token endpoint for the browser and phone voice channels."""
from __future__ import annotations

import os
import time
from typing import Any, Dict

from fastapi import APIRouter, HTTPException
from livekit import api

router = APIRouter(prefix="/api/voice", tags=["voice"])


@router.post("/token")
def token(room: str = "demo", identity: str = "caller") -> Dict[str, Any]:
    key = os.environ.get("LIVEKIT_API_KEY", "")
    secret = os.environ.get("LIVEKIT_API_SECRET", "")
    url = os.environ.get("LIVEKIT_URL", "")
    if not (key and secret and url):
        raise HTTPException(status_code=503, detail="voice channel is not configured")
    at = (api.AccessToken(key, secret)
          .with_identity(identity)
          .with_name(identity)
          .with_grants(api.VideoGrants(room_join=True, room=room))
          .with_ttl(15 * 60))
    return {"url": url, "room": room, "token": at.to_jwt(), "expires_in": 900,
            "issued_at": int(time.time())}
