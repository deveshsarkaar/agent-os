import uuid

import pytest
from sqlalchemy import select

from app.budgets import TenantBudget
from app.budgets.service import BudgetExceededError, audit_exceeded, set_limits, usage
from app.db import Base, SessionLocal, engine
from app.leads import Lead
from app.models import AuditEvent, EventOutbox
from app.orchestrator import enqueue


def auth(client, company):
    email = "budget-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": company,
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    return ({"Authorization": "Bearer " + resp.json()["token"]},
            resp.json()["tenant_id"])


def _ensure_table():
    Base.metadata.create_all(bind=engine, tables=[TenantBudget.__table__])


def test_set_get_limits_and_usage(client):
    _ensure_table()
    headers, tenant_id = auth(client, "Budget Basic")
    resp = client.get("/api/budgets", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["limits"] == {"leads": None, "runs": None, "messages": None}

    resp = client.put("/api/budgets", headers=headers,
                      json={"leads": 100, "runs": 50, "messages": 200})
    assert resp.status_code == 200, resp.text
    assert resp.json()["limits"] == {"leads": 100, "runs": 50, "messages": 200}
    assert resp.json()["usage"] == {"leads": 0, "runs": 0, "messages": 0}

    with SessionLocal() as db:
        db.add(Lead(tenant_id=tenant_id, name="A", phone="9999999999", source="test"))
        db.add(EventOutbox(tenant_id=tenant_id, kind="message.sent", payload="{}"))
        db.add(EventOutbox(tenant_id=tenant_id, kind="run.started", payload="{}"))
        db.commit()
        assert usage(db, tenant_id) == {"leads": 1, "runs": 0, "messages": 1}
        actions = [row.action for row in db.scalars(select(AuditEvent).where(
            AuditEvent.tenant_id == tenant_id)).all()]
    assert "budget.updated" in actions


def test_limits_are_tenant_scoped(client):
    _ensure_table()
    headers_a, _ = auth(client, "Budget A")
    headers_b, _ = auth(client, "Budget B")
    client.put("/api/budgets", headers=headers_a,
               json={"leads": 1, "runs": 1, "messages": 1})
    resp = client.get("/api/budgets", headers=headers_b)
    assert resp.json()["limits"] == {"leads": None, "runs": None, "messages": None}


def test_negative_limit_rejected_and_demo_read_only(client):
    _ensure_table()
    headers, _ = auth(client, "Budget Negative")
    resp = client.put("/api/budgets", headers=headers,
                      json={"leads": -1, "runs": None, "messages": None})
    assert resp.status_code == 422, resp.text
    # Demo mode: GET without a token reads the demo tenant, PUT stays 401.
    assert client.get("/api/budgets").status_code == 200
    assert client.put("/api/budgets", json={"runs": 1}).status_code == 401


def test_run_blocked_at_limit_with_typed_402_and_audit(client):
    _ensure_table()
    _, tenant_id = auth(client, "Budget Runs")
    with SessionLocal() as db:
        set_limits(db, tenant_id, {"leads": None, "runs": 1, "messages": None})
        db.commit()
    with SessionLocal() as db:
        run = enqueue(db, tenant_id, "lead_response", {}, "budget-run-1-%s" % tenant_id)
        assert run.id is not None
    with SessionLocal() as db:
        with pytest.raises(BudgetExceededError) as raised:
            enqueue(db, tenant_id, "lead_response", {}, "budget-run-2-%s" % tenant_id)
        db.rollback()
        error = raised.value
        assert error.status_code == 402
        assert error.detail()["code"] == "budget_exceeded"
        assert error.detail()["resource"] == "runs"
        assert error.detail()["limit"] == 1 and error.detail()["used"] == 1
        audit_exceeded(db, error)
        actions = [row.action for row in db.scalars(select(AuditEvent).where(
            AuditEvent.tenant_id == tenant_id)).all()]
    assert "budget.exceeded" in actions


def test_unlimited_tenant_runs_freely(client):
    _ensure_table()
    _, tenant_id = auth(client, "Budget Unlimited")
    with SessionLocal() as db:
        for index in range(3):
            enqueue(db, tenant_id, "lead_response", {},
                    "budget-free-%s-%s" % (tenant_id, index))
        assert usage(db, tenant_id)["runs"] == 3
