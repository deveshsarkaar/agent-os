"""LiveKit access-token minting for the voice channel.

Stdlib only (HS256 JWT via hmac) so the API boots without the livekit SDK.
Configuration comes from the environment; when any of LIVEKIT_URL,
LIVEKIT_API_KEY or LIVEKIT_API_SECRET is missing the channel is unconfigured
and callers must answer 503 instead of minting a token.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from typing import Mapping, Optional

TTL_SECONDS = 15 * 60  # 900 seconds


@dataclass(frozen=True)
class LiveKitConfig:
    url: str = ""
    api_key: str = ""
    api_secret: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.url and self.api_key and self.api_secret)


def load_config(env: Optional[Mapping[str, str]] = None) -> LiveKitConfig:
    source = os.environ if env is None else env
    return LiveKitConfig(
        url=source.get("LIVEKIT_URL", "").strip(),
        api_key=source.get("LIVEKIT_API_KEY", "").strip(),
        api_secret=source.get("LIVEKIT_API_SECRET", "").strip(),
    )


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def issue_token(key: str, secret: str, room: str, identity: str,
                now: int | None = None,
                metadata: str | None = None) -> str:
    """Mint a 15-minute LiveKit JWT for one identity in one room.

    The video grant lets the caller join that room and publish/subscribe
    audio (and data), which a bare roomJoin grant does not allow.
    ``metadata`` (named-agent JSON) rides in the room configuration so
    the worker knows who speaks, and as participant metadata as a
    fallback; without it the claims are exactly as before.
    """
    issued = int(time.time()) if now is None else now
    header = {"alg": "HS256", "typ": "JWT"}
    claims = {
        "iss": key,
        "sub": identity,
        "name": identity,
        "iat": issued,
        "nbf": issued,
        "exp": issued + TTL_SECONDS,
        "video": {
            "roomJoin": True,
            "room": room,
            "canPublish": True,
            "canSubscribe": True,
            "canPublishData": True,
        },
    }
    if metadata:
        claims["metadata"] = metadata
        claims["roomConfig"] = {"name": room, "metadata": metadata}
    signing = "%s.%s" % (_b64(json.dumps(header).encode()),
                         _b64(json.dumps(claims).encode()))
    signature = hmac.new(secret.encode(), signing.encode(), hashlib.sha256).digest()
    return "%s.%s" % (signing, _b64(signature))
