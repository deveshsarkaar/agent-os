import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import Base, SessionLocal, engine
from app.leads import Lead
from app.leads.routes import router
from app.models import Tenant, WorkflowRun


@pytest.fixture(scope="module")
def leads_client():
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        yield client


@pytest.fixture(scope="module")
def tenants(leads_client):
    Base.metadata.create_all(bind=engine)
    slugs = []
    with SessionLocal() as db:
        for label in ("a", "b"):
            slug = "lead-%s-%s" % (label, uuid.uuid4().hex[:8])
            db.add(Tenant(slug=slug, name="Lead " + label))
            slugs.append(slug)
        db.commit()
    return slugs


def payload(tenant, phone="9876543210"):
    return {"tenant": tenant, "name": "Riya", "phone": phone, "source": "portal",
            "message": "2BHK chahiye", "budget": 8000000}


def test_valid_lead_enqueues_run(leads_client, tenants):
    resp = leads_client.post("/api/leads", json=payload(tenants[0], "9000000001"))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["lead_id"] and body["run_id"] and body["duplicate"] is False
    with SessionLocal() as db:
        lead = db.get(Lead, body["lead_id"])
        run = db.get(WorkflowRun, body["run_id"])
        assert lead.tenant_id == run.tenant_id
        assert run.workflow_key == "lead_response"


@pytest.mark.parametrize("patch", [
    {"phone": "12345"}, {"phone": "1" * 16}, {"name": "  "}, {"source": ""},
])
def test_invalid_lead_422(leads_client, tenants, patch):
    body = payload(tenants[0], "9000000002")
    body.update(patch)
    assert leads_client.post("/api/leads", json=body).status_code == 422


def test_same_day_duplicate_one_run(leads_client, tenants):
    first = leads_client.post("/api/leads", json=payload(tenants[0], "9000000003")).json()
    second = leads_client.post("/api/leads", json=payload(tenants[0], "9000000003")).json()
    assert second["duplicate"] is True
    assert second["run_id"] == first["run_id"]
    with SessionLocal() as db:
        runs = db.scalars(select(WorkflowRun).where(
            WorkflowRun.idempotency_key == db.get(WorkflowRun, first["run_id"]).idempotency_key)).all()
        assert len(runs) == 1


def test_different_phone_new_run(leads_client, tenants):
    a = leads_client.post("/api/leads", json=payload(tenants[0], "9000000004")).json()
    b = leads_client.post("/api/leads", json=payload(tenants[0], "9000000005")).json()
    assert a["run_id"] != b["run_id"] and b["duplicate"] is False


def test_cross_tenant_isolation(leads_client, tenants):
    a = leads_client.post("/api/leads", json=payload(tenants[0], "9000000006")).json()
    b = leads_client.post("/api/leads", json=payload(tenants[1], "9000000006")).json()
    assert b["duplicate"] is False and a["run_id"] != b["run_id"]
    with SessionLocal() as db:
        assert db.get(Lead, a["lead_id"]).tenant_id != db.get(Lead, b["lead_id"]).tenant_id
