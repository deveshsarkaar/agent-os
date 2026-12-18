"""Token endpoint for the browser and phone voice channels.

GET /api/voice/token issues a 15-minute LiveKit JWT (HS256, stdlib only so the
API boots without the livekit SDK). Unconfigured deployments answer 503.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any, Dict

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/voice", tags=["voice"])
TTL_SECONDS = 15 * 60


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def issue_token(key: str, secret: str, room: str, identity: str,
                now: int | None = None) -> str:
    issued = int(time.time()) if now is None else now
    header = {"alg": "HS256", "typ": "JWT"}
    claims = {
        "iss": key,
        "sub": identity,
        "name": identity,
        "iat": issued,
        "nbf": issued,
        "exp": issued + TTL_SECONDS,
        "video": {"roomJoin": True, "room": room},
    }
    signing = "%s.%s" % (_b64(json.dumps(header).encode()),
                         _b64(json.dumps(claims).encode()))
    signature = hmac.new(secret.encode(), signing.encode(), hashlib.sha256).digest()
    return "%s.%s" % (signing, _b64(signature))


@router.get("/token")
def token(room: str = "demo", identity: str = "caller") -> Dict[str, Any]:
    key = os.environ.get("LIVEKIT_API_KEY", "")
    secret = os.environ.get("LIVEKIT_API_SECRET", "")
    url = os.environ.get("LIVEKIT_URL", "")
    if not (key and secret and url):
        raise HTTPException(status_code=503, detail="voice channel is not configured")
    return {"url": url, "room": room, "token": issue_token(key, secret, room, identity),
            "expires_in": TTL_SECONDS, "issued_at": int(time.time())}
