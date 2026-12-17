"""LiveKit voice token minting, gated on a trusted room authorization contract."""
from __future__ import annotations

import os
import time
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/voice", tags=["voice"])
TOKEN_TTL_SECONDS = 15 * 60


def _mint_token(*, key: str, secret: str, url: str, room: str, identity: str) -> dict[str, Any]:
    """Sign a join token for a room and participant already authorized by the server."""
    from livekit import api  # Optional dependency; the platform API must boot without it.

    issued_at = int(time.time())
    token = (
        api.AccessToken(key, secret)
        .with_identity(identity)
        .with_name(identity)
        .with_grants(api.VideoGrants(room_join=True, room=room))
        .with_ttl(timedelta(seconds=TOKEN_TTL_SECONDS))
        .to_jwt()
    )
    return {"url": url, "room": room, "token": token, "expires_in": TOKEN_TTL_SECONDS,
            "issued_at": issued_at}


@router.post("/token")
def token(room: str = "demo", identity: str = "caller") -> dict[str, Any]:
    """Report voice availability without trusting the caller's room or identity."""
    if not all(os.environ.get(name, "").strip()
               for name in ("LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "LIVEKIT_URL")):
        raise HTTPException(status_code=503, detail="voice channel is not configured")

    # Tenant membership is not room permission. Do not pass client-supplied values to the
    # minter until the server can authorize a room and bind a participant identity.
    raise HTTPException(status_code=503, detail="voice room authorization is not configured")
