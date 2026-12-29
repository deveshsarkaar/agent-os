"""M-PROD-07 observability: headers, request id, JSON logs, health, limits.

Rate-limit counters are database-backed and shared, so each rate-limit
test resets the bucket table first; limits are tightened through the
same env vars production uses.
No live network.
"""
import json
import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app.db import get_db
from app.main import create_app
from app.observability import log_request, redact


@pytest.fixture()
def fresh_client():
    from app.observability import RateLimiter

    RateLimiter().reset()  # shared DB counters: start each test empty
    with TestClient(create_app()) as test_client:
        yield test_client


def register(client):
    email = "hardening-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": "Hardening Co", "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return {"Authorization": "Bearer " + body["token"]}, body["tenant_id"], email


# ---------------------------------------------------------------- headers
def test_security_headers_on_success_and_error(client):
    ok = client.get("/healthz")
    assert ok.status_code == 200
    err = client.get("/api/me")  # 401, no token
    assert err.status_code == 401
    missing = client.get("/api/does-not-exist")
    assert missing.status_code == 404
    for resp in (ok, err, missing):
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["x-frame-options"] == "SAMEORIGIN"
        assert "strict-origin" in resp.headers["referrer-policy"]
        assert "camera=(self)" in resp.headers["permissions-policy"]
        assert "microphone=(self)" in resp.headers["permissions-policy"]
        assert "frame-ancestors 'self'" in resp.headers["content-security-policy"]
        assert resp.headers["x-request-id"]


def test_hsts_only_on_https():
    with TestClient(create_app(), base_url="https://testserver") as https_client:
        resp = https_client.get("/healthz")
        assert "max-age=31536000" in resp.headers["strict-transport-security"]
    with TestClient(create_app()) as http_client:
        assert "strict-transport-security" not in http_client.get("/healthz").headers


# ------------------------------------------------------------- request id
def test_request_id_echoed_when_valid_and_generated_otherwise(client):
    echoed = client.get("/healthz", headers={"X-Request-ID": "trace-abc_123"})
    assert echoed.headers["x-request-id"] == "trace-abc_123"
    generated = client.get("/healthz")
    assert len(generated.headers["x-request-id"]) >= 16
    # Header-injection shaped ids are replaced, never reflected.
    bad = client.get("/healthz", headers={"X-Request-ID": "bad id with spaces!"})
    assert bad.headers["x-request-id"] != "bad id with spaces!"


# ------------------------------------------------------------ health/ready
def test_healthz_no_auth_and_readyz_checks_db(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    ready = client.get("/readyz")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "database": "ok"}
    # Pre-existing probes keep their contract.
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/ready").status_code == 200


def test_readyz_503_when_db_down_without_leaking_detail():
    app = create_app()

    class BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise RuntimeError("connect failed postgresql://user:s3cret@db.internal/x")

    def broken_db():
        yield BrokenSession()

    app.dependency_overrides[get_db] = broken_db
    with TestClient(app) as broken_client:
        resp = broken_client.get("/readyz")
    assert resp.status_code == 503
    assert resp.json() == {"status": "not_ready", "database": "error"}
    assert "s3cret" not in resp.text and "db.internal" not in resp.text


# ------------------------------------------------------------------- logs
def test_json_access_log_fields_and_no_token(client, caplog):
    headers, tenant_id, _email = register(client)
    token = headers["Authorization"].split(" ", 1)[1]
    with caplog.at_level(logging.INFO, logger="agentos.http"):
        resp = client.get("/api/me", headers={**headers, "X-Request-ID": "log-test-1"})
    assert resp.status_code == 200
    assert token not in caplog.text
    records = [json.loads(r.message) for r in caplog.records
               if r.name == "agentos.http"]
    record = [r for r in records if r["request_id"] == "log-test-1"][-1]
    assert record["method"] == "GET"
    assert record["path"] == "/api/me"
    assert record["status"] == 200
    assert record["duration_ms"] >= 0
    assert record["tenant_id"] == str(tenant_id)


def test_log_redaction_strips_secrets(caplog):
    secret = "super-secret-value-123"
    with caplog.at_level(logging.INFO, logger="agentos.http"):
        log_request({
            "event": "probe",
            "headers": {"Authorization": "Bearer " + secret},
            "password": secret,
            "nested": {"api_key": secret, "note": "ok"},
            "dsn": "postgresql://agentos:%s@db.internal:5432/app" % secret,
            "path": "/api/x?token=%s&keep=1" % secret,
        })
    assert secret not in caplog.text
    record = json.loads(caplog.records[-1].message)
    assert record["headers"]["Authorization"] == "[redacted]"
    assert record["password"] == "[redacted]"
    assert record["nested"] == {"api_key": "[redacted]", "note": "ok"}
    assert record["dsn"] == "[redacted]"  # the key itself names a credential
    assert redact("postgresql://agentos:%s@db.internal/app" % secret) == \
        "postgresql://[redacted]@db.internal/app"
    assert redact("Bearer abc.def") == "Bearer [redacted]"


# ------------------------------------------------------------- rate limits
def test_token_rate_limit_429_retry_after_and_other_token_ok(fresh_client, monkeypatch):
    headers, _tenant, email = register(fresh_client)
    monkeypatch.setenv("RATE_LIMIT_TOKEN_PER_WINDOW", "2")
    monkeypatch.setenv("RATE_LIMIT_TENANT_PER_WINDOW", "10000")
    assert fresh_client.get("/api/me", headers=headers).status_code == 200
    assert fresh_client.get("/api/me", headers=headers).status_code == 200
    blocked = fresh_client.get("/api/me", headers=headers)
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1
    assert blocked.headers["x-content-type-options"] == "nosniff"
    # A fresh login is a different token bucket and still works.
    login = fresh_client.post("/api/auth/login", json={
        "email": email, "password": "strong-pass-123"})
    assert login.status_code == 200, login.text
    fresh = {"Authorization": "Bearer " + login.json()["token"]}
    assert fresh_client.get("/api/me", headers=fresh).status_code == 200


def test_tenant_rate_limit_isolated_between_tenants(fresh_client, monkeypatch):
    headers_a, _ta, _ea = register(fresh_client)
    headers_b, _tb, _eb = register(fresh_client)
    monkeypatch.setenv("RATE_LIMIT_TOKEN_PER_WINDOW", "10000")
    monkeypatch.setenv("RATE_LIMIT_TENANT_PER_WINDOW", "2")
    assert fresh_client.get("/api/me", headers=headers_a).status_code == 200
    assert fresh_client.get("/api/me", headers=headers_a).status_code == 200
    assert fresh_client.get("/api/me", headers=headers_a).status_code == 429
    # Tenant B has its own budget.
    assert fresh_client.get("/api/me", headers=headers_b).status_code == 200


def test_unauthenticated_bucket_and_health_exempt(fresh_client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_TOKEN_PER_WINDOW", "2")
    monkeypatch.setenv("RATE_LIMIT_TENANT_PER_WINDOW", "10000")
    assert fresh_client.get("/api/me").status_code == 401
    assert fresh_client.get("/api/me").status_code == 401
    assert fresh_client.get("/api/me").status_code == 429
    # Probes are never rate limited, even with the bucket exhausted.
    for _ in range(5):
        assert fresh_client.get("/healthz").status_code == 200
        assert fresh_client.get("/readyz").status_code == 200
