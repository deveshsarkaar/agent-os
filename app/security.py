"""Password hashing, signed tokens and the tenant guard."""
import base64
import hashlib
import hmac
import json
import os
import time

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import Membership, User

ITERATIONS = 240_000


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return "pbkdf2$%d$%s$%s" % (ITERATIONS, base64.b64encode(salt).decode(), base64.b64encode(digest).decode())


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt_b64, digest_b64 = stored.split("$")
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(iterations))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def issue_token(user_id: int) -> str:
    payload = {"sub": user_id, "exp": int(time.time()) + settings.token_ttl_seconds}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    sig = _b64(hmac.new(settings.jwt_secret.encode(), body.encode(), hashlib.sha256).digest())
    return body + "." + sig


def decode_token(token: str) -> dict:
    body, _, sig = token.partition(".")
    expected = _b64(hmac.new(settings.jwt_secret.encode(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        raise HTTPException(status_code=401, detail="invalid token")
    payload = json.loads(_unb64(body))
    if int(payload.get("exp", 0)) < int(time.time()):
        raise HTTPException(status_code=401, detail="token expired")
    return payload


def current_user(authorization: str = Header(default=""), db: Session = Depends(get_db)) -> User:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    payload = decode_token(authorization.split(" ", 1)[1])
    user = db.get(User, int(payload["sub"]))
    if user is None:
        raise HTTPException(status_code=401, detail="unknown user")
    return user


def require_membership(db: Session, user: User, tenant_id: int) -> Membership:
    membership = db.scalar(select(Membership).where(Membership.tenant_id == tenant_id, Membership.user_id == user.id))
    if membership is None:
        raise HTTPException(status_code=403, detail="not a member of this tenant")
    return membership


def resolve_tenant(user: User, db: Session, tenant_header: str = "") -> int:
    """Tenant comes from the server-side membership list, never from a trusted payload field."""
    rows = db.scalars(select(Membership).where(Membership.user_id == user.id)).all()
    if not rows:
        raise HTTPException(status_code=403, detail="no tenant membership")
    if tenant_header:
        try:
            wanted = int(tenant_header)
        except ValueError:
            raise HTTPException(status_code=400, detail="bad tenant header")
        for row in rows:
            if row.tenant_id == wanted:
                return wanted
        raise HTTPException(status_code=403, detail="not a member of this tenant")
    return rows[0].tenant_id
