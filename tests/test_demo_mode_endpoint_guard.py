"""Demo read endpoints are public only behind DEMO_MODE.

With demo off and no bearer token every demo read answers 401; with
demo on they serve the explicit demo tenant; a forged X-Tenant-Id
never opens another tenant, with or without a token. Production also
serves no /openapi.json (or /docs, /redoc).
"""
import uuid
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import create_app

DEMO_READS = [
    "/api/leads",
    "/api/kpis",
    "/api/agents",
    "/api/bootstrap",
    "/api/company/overview",
    "/api/company/workforce",
    "/api/tenants/me",
    "/api/integrations",
    "/api/meetings/live",
    "/api/reports/digest",
    # Same dashboard family, guarded together with the list above.
    "/api/departments",
    "/api/industry-demo",
]


@contextmanager
def setting(name, value):
    old = getattr(settings, name)
    object.__setattr__(settings, name, value)
    try:
        yield
    finally:
        object.__setattr__(settings, name, old)


def register(client, company):
    email = "guard-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": company,
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return {"Authorization": "Bearer " + body["token"]}, body["tenant_id"]


@pytest.mark.parametrize("path", DEMO_READS)
def test_demo_read_401_without_token_when_demo_off(client, path):
    with setting("demo_mode", False):
        assert client.get(path).status_code == 401


@pytest.mark.parametrize("path", DEMO_READS)
def test_demo_read_200_without_token_when_demo_on(client, path):
    with setting("demo_mode", True):
        resp = client.get(path)
        # /api/meetings/live honestly 404s when no meeting is live;
        # the guard contract is that it is not a 401 in demo mode.
        allowed = (200, 404) if path == "/api/meetings/live" else (200,)
        assert resp.status_code in allowed, (path, resp.text)


def test_forged_tenant_header_never_opens_other_tenant(client):
    headers_a, _tenant_a = register(client, "Guard Alpha Co")
    _headers_b, tenant_b = register(client, "Guard Beta Co")
    forged = {**headers_a, "X-Tenant-Id": str(tenant_b)}
    with setting("demo_mode", False):
        me = client.get("/api/tenants/me", headers=forged)
        assert me.status_code == 200, me.text
        assert me.json()["tenant_id"] != tenant_b
        boot = client.get("/api/bootstrap", headers=forged)
        assert boot.status_code == 200, boot.text
        assert boot.json()["company"]["name"] == "Guard Alpha Co"
    # No token at all: the header cannot pick a tenant in demo mode
    # either -- only the explicit demo tenant is served.
    with setting("demo_mode", True):
        me = client.get("/api/tenants/me",
                        headers={"X-Tenant-Id": str(tenant_b)})
        assert me.status_code == 200, me.text
        assert me.json()["slug"] == settings.demo_tenant_slug


def test_openapi_off_in_production_on_elsewhere():
    with setting("environment", "production"):
        prod = TestClient(create_app())
        assert prod.get("/openapi.json").status_code == 404
        assert prod.get("/docs").status_code == 404
        assert prod.get("/redoc").status_code == 404
    with setting("environment", "development"):
        dev = TestClient(create_app())
        assert dev.get("/openapi.json").status_code == 200
