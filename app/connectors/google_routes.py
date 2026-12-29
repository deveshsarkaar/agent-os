"""Google OAuth connect/callback/status routes (M-PROD-05).

Mounted through ``app.meetings.routes`` (the router ``app.main`` already
includes); this ticket's fence does not allow editing ``app.main``, so no
new ``include_router`` line is needed there.

Connect and status require an authenticated tenant member. The callback is
the browser redirect back from Google, so it carries no bearer token: the
tenant comes only from the HMAC-signed, single-use, expiring ``state``
(CSRF validation in ``app.connectors.google.verify_state``).
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import current_user, resolve_tenant
from .google import (GoogleClient, GoogleError, authorization_url,
                     connection_status, refresh_token, store_refresh_token,
                     token_ref, verify_state)

router = APIRouter(prefix="/api/connectors/google", tags=["connectors-google"])


def _tenant(authorization: str = Header(default=""),
            x_tenant_id: str = Header(default=""),
            db: Session = Depends(get_db)) -> int:
    user: User = current_user(authorization, db)
    return resolve_tenant(user, db, x_tenant_id)


def _http_error(exc: GoogleError) -> HTTPException:
    status = 400 if exc.code in ("invalid_state", "invalid_request") else 502
    if exc.code == "not_connected":
        status = 409
    return HTTPException(status_code=status,
                         detail={"code": exc.code, "message": str(exc)})


@router.get("/status")
def status(tenant_id: int = Depends(_tenant)) -> Dict[str, Any]:
    return connection_status(tenant_id)


@router.get("/connect")
def connect(tenant_id: int = Depends(_tenant)) -> Dict[str, Any]:
    try:
        url = authorization_url(tenant_id)
    except GoogleError as exc:
        raise _http_error(exc) from exc
    return {"status": "connect_url_ready", "provider": "google",
            "authorization_url": url, "token_ref": token_ref(tenant_id)}


@router.get("/callback")
def callback(code: str = Query(default=""), state: str = Query(default=""),
             error: str = Query(default="")) -> Dict[str, Any]:
    try:
        tenant_id = verify_state(state)
    except GoogleError as exc:
        raise _http_error(exc) from exc
    if error:
        raise HTTPException(
            status_code=400,
            detail={"code": "oauth_denied",
                    "message": "google authorization was not granted"})
    if not code:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_request",
                    "message": "oauth callback is missing its code"})
    try:
        tokens = GoogleClient().exchange_code(code)
        new_refresh = str(tokens.get("refresh_token") or "")
        if new_refresh:
            store_refresh_token(tenant_id, new_refresh)
        elif not refresh_token(tenant_id):
            # Google only returns a refresh token on consent; without one
            # (and none already provisioned) this tenant is NOT connected.
            return {"status": "not_connected", "provider": "google",
                    "reason": "google returned no refresh token; reconnect "
                              "with consent to grant offline access",
                    "token_ref": token_ref(tenant_id)}
    except GoogleError as exc:
        raise _http_error(exc) from exc
    return {"status": "connected", "provider": "google",
            "token_ref": token_ref(tenant_id)}
