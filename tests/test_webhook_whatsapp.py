import hashlib
import hmac
import json
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.connectors.webhook import router
from app.db import Base, SessionLocal, engine
from app.leads import Lead
from app.models import Tenant, WorkflowRun

SECRET = "test-app-secret"
VERIFY = "test-verify-token"


@pytest.fixture(scope="module")
def hook_client():
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        yield client


@pytest.fixture(scope="module")
def tenant_slug(hook_client):
    Base.metadata.create_all(bind=engine)
    slug = "hook-%s" % uuid.uuid4().hex[:8]
    with SessionLocal() as db:
        db.add(Tenant(slug=slug, name="Hook Tenant"))
        db.commit()
    return slug


@pytest.fixture(autouse=True)
def env(monkeypatch, tenant_slug):
    monkeypatch.setenv("WHATSAPP_APP_SECRET", SECRET)
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", VERIFY)
    monkeypatch.setenv("WHATSAPP_TENANT_SLUG", tenant_slug)


def payload(phone="919876543210", text="2BHK chahiye"):
    return {"entry": [{"changes": [{"value": {
        "contacts": [{"wa_id": phone, "profile": {"name": "Riya"}}],
        "messages": [{"from": phone, "type": "text", "text": {"body": text}}],
    }}]}]}


def signed(body: bytes):
    return {"X-Hub-Signature-256": "sha256=" + hmac.new(
        SECRET.encode(), body, hashlib.sha256).hexdigest()}


def test_verify_challenge(hook_client):
    resp = hook_client.get("/api/webhooks/whatsapp", params={
        "hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "12345"})
    assert resp.status_code == 200 and resp.text == "12345"
    bad = hook_client.get("/api/webhooks/whatsapp", params={
        "hub.mode": "subscribe", "hub.verify_token": "galat", "hub.challenge": "12345"})
    assert bad.status_code == 403


def test_bad_signature_403(hook_client):
    body = json.dumps(payload()).encode()
    assert hook_client.post("/api/webhooks/whatsapp", content=body,
                            headers={"X-Hub-Signature-256": "sha256=deadbeef"}).status_code == 403
    assert hook_client.post("/api/webhooks/whatsapp", content=body).status_code == 403


def test_text_creates_lead_and_run(hook_client, tenant_slug):
    body = json.dumps(payload("919000000001")).encode()
    resp = hook_client.post("/api/webhooks/whatsapp", content=body, headers=signed(body))
    assert resp.status_code == 200, resp.text
    assert resp.json()["processed"] == 1
    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.slug == tenant_slug))
        lead = db.scalar(select(Lead).where(Lead.tenant_id == tenant.id,
                                            Lead.phone == "919000000001"))
        assert lead is not None and lead.source == "whatsapp" and lead.name == "Riya"
        runs = db.scalars(select(WorkflowRun).where(
            WorkflowRun.tenant_id == tenant.id,
            WorkflowRun.workflow_key == "lead_response")).all()
        assert len(runs) == 1


def test_repeat_same_day_one_run(hook_client, tenant_slug):
    body = json.dumps(payload("919000000002")).encode()
    for _ in range(2):
        resp = hook_client.post("/api/webhooks/whatsapp", content=body, headers=signed(body))
        assert resp.status_code == 200
    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.slug == tenant_slug))
        leads = db.scalars(select(Lead).where(Lead.tenant_id == tenant.id,
                                              Lead.phone == "919000000002")).all()
        assert len(leads) == 1
        runs = db.scalars(select(WorkflowRun).where(
            WorkflowRun.tenant_id == tenant.id,
            WorkflowRun.payload.like("%919000000002%"))).all()
        assert len(runs) == 1
