"""Password hashing, signed tokens and the tenant guard."""
import base64
import hashlib
import hmac
import json
import os
import threading
import time
import uuid

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import bind_tenant, get_db
from .models import Membership, Tenant, User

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
    # jti makes every login's token distinct, so revoking one session
    # (logout) never revokes the same user's other sessions.
    payload = {"sub": user_id, "jti": uuid.uuid4().hex,
               "exp": int(time.time()) + settings.token_ttl_seconds}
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


# ---------------------------------------------------------- revocation
# Logout revokes the presented token. Only its SHA-256 is kept, until the
# token's own expiry, then the entry is dropped. In-memory like the rate
# limiter: right for the single-instance deploy; a shared store is the
# multi-instance follow-up. Tokens issued before jti existed still revoke
# correctly because the hash covers the whole token.
_revoked: dict = {}
_revoked_lock = threading.Lock()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def revoke_token(token: str) -> None:
    try:
        expires = int(decode_token(token).get("exp", 0))
    except Exception:  # noqa: BLE001 - revoking a bad token is a no-op
        return
    now = int(time.time())
    with _revoked_lock:
        for key in [k for k, exp in _revoked.items() if exp <= now]:
            del _revoked[key]
        if expires > now:
            _revoked[_token_hash(token)] = expires


def is_revoked(token: str) -> bool:
    now = int(time.time())
    with _revoked_lock:
        expires = _revoked.get(_token_hash(token))
        if expires is None:
            return False
        if expires <= now:
            del _revoked[_token_hash(token)]
            return False
        return True


def current_user(authorization: str = Header(default=""), db: Session = Depends(get_db)) -> User:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    token = authorization.split(" ", 1)[1]
    payload = decode_token(token)
    if is_revoked(token):
        raise HTTPException(status_code=401, detail="token revoked")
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
    """Resolve exactly one tenant for this request and bind the session to it.

    The tenant comes from the authenticated user's server-side memberships.
    The header may only *select among* those memberships (a member of two
    tenants can switch); a missing, malformed or forged header falls back to
    the user's own first membership, never to another tenant.  A
    client-supplied tenant field in a payload is never consulted.  In demo
    mode a user with no membership resolves to the explicit demo tenant.
    """
    # Identity resolution itself must see every membership of this user, so
    # it runs unbound; the chosen tenant is bound immediately afterwards.
    was_guarded = db.info.pop("tenant_guard", False)
    db.info.pop("tenant_id", None)
    try:
        rows = db.scalars(
            select(Membership).where(Membership.user_id == user.id)
            .order_by(Membership.id)).all()
    finally:
        if was_guarded:
            db.info["tenant_guard"] = True
    if not rows:
        if settings.demo_mode:
            demo = db.scalar(select(Tenant).where(Tenant.slug == settings.demo_tenant_slug))
            if demo is not None:
                return bind_tenant(db, demo.id)
        raise HTTPException(status_code=403, detail="no tenant membership")
    chosen = rows[0].tenant_id
    if tenant_header:
        try:
            wanted = int(tenant_header)
        except (TypeError, ValueError):
            wanted = None
        if wanted is not None and any(row.tenant_id == wanted for row in rows):
            chosen = wanted
    return bind_tenant(db, chosen)


def current_tenant_id(user: User = Depends(current_user),
                      x_tenant_id: str = Header(default=""),
                      db: Session = Depends(get_db)) -> int:
    """FastAPI dependency: the request's one tenant, session already bound."""
    return resolve_tenant(user, db, x_tenant_id)


def demo_read_tenant_id(authorization: str = Header(default=""),
                        x_tenant_id: str = Header(default=""),
                        db: Session = Depends(get_db)) -> int:
    """Tenant for the three demo-readable GETs only.

    With a bearer token this is exactly the normal authenticated
    resolution. Without one, only demo mode may resolve the explicit
    demo tenant (the demo page sends no token); outside demo mode the
    answer stays 401. Writes never use this dependency.
    """
    if authorization.startswith("Bearer "):
        user = current_user(authorization, db)
        return resolve_tenant(user, db, x_tenant_id)
    if authorization:
        raise HTTPException(status_code=401, detail="invalid authorization")
    if not settings.demo_mode:
        raise HTTPException(status_code=401, detail="missing bearer token")
    demo = db.scalar(select(Tenant).where(Tenant.slug == settings.demo_tenant_slug))
    if demo is None:
        raise HTTPException(status_code=404, detail="demo tenant not found")
    return bind_tenant(db, demo.id)
