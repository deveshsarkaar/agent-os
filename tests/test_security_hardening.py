"""M-PROD-07 session revocation: logout kills the presented token only."""
import base64
import hashlib
import hmac
import json
import time
import uuid

from app import security
from app.config import settings


def register(client):
    email = "revoke-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": "Revoke Co", "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    return email, resp.json()["token"]


def login(client, email):
    resp = client.post("/api/auth/login", json={
        "email": email, "password": "strong-pass-123"})
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


def bearer(token):
    return {"Authorization": "Bearer " + token}


def test_logout_revokes_token_other_session_survives(client):
    email, token_one = register(client)
    token_two = login(client, email)
    assert token_one != token_two  # jti: each login is its own session
    assert client.get("/api/me", headers=bearer(token_one)).status_code == 200

    out = client.post("/api/auth/logout", headers=bearer(token_one))
    assert out.status_code == 200, out.text
    assert out.json() == {"ok": True, "revoked": True}

    rejected = client.get("/api/me", headers=bearer(token_one))
    assert rejected.status_code == 401
    assert rejected.json()["detail"] == "token revoked"
    # The other session and a fresh login are unaffected.
    assert client.get("/api/me", headers=bearer(token_two)).status_code == 200
    assert client.get("/api/me", headers=bearer(login(client, email))).status_code == 200
    # Logging out again with the dead token is a 401, not a silent ok.
    assert client.post("/api/auth/logout", headers=bearer(token_one)).status_code == 401


def test_logout_requires_auth(client):
    assert client.post("/api/auth/logout").status_code == 401
    assert client.post("/api/auth/logout",
                       headers=bearer("not-a-token")).status_code == 401


def test_revocation_store_keeps_hash_not_raw_token(client):
    _email, token = register(client)
    assert client.post("/api/auth/logout", headers=bearer(token)).status_code == 200
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import RevokedToken

    with SessionLocal() as db:
        hashes = db.scalars(select(RevokedToken.token_hash)).all()
    assert token not in hashes  # raw token never stored
    assert hashlib.sha256(token.encode()).hexdigest() in hashes
    assert security.is_revoked(token)


def test_pre_jti_token_still_works_and_revokes(client):
    email, _token = register(client)
    me = client.get("/api/me", headers=bearer(login(client, email)))
    user_id = me.json()["id"]
    # Token in the old format: sub + exp, no jti.
    payload = {"sub": user_id, "exp": int(time.time()) + 3600}
    body = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode()).rstrip(b"=").decode()
    sig = base64.urlsafe_b64encode(hmac.new(
        settings.jwt_secret.encode(), body.encode(), hashlib.sha256
    ).digest()).rstrip(b"=").decode()
    legacy = body + "." + sig
    assert client.get("/api/me", headers=bearer(legacy)).status_code == 200
    assert client.post("/api/auth/logout", headers=bearer(legacy)).status_code == 200
    assert client.get("/api/me", headers=bearer(legacy)).status_code == 401
