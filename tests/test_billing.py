"""M6 billing, licence and admin console API."""
import hashlib
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.db import Base, SessionLocal, engine, make_engine
from app.migrations.billing import apply as apply_billing_migration
from app.models import AuditEvent, Licence


def auth(client, company):
    email = "billing-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": company,
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    return ({"Authorization": "Bearer " + resp.json()["token"]},
            resp.json()["tenant_id"], email)


def admin_auth(client, monkeypatch, company="Billing Admin Co"):
    headers, tenant_id, email = auth(client, company)
    monkeypatch.setenv("PLATFORM_ADMIN_EMAILS", email)
    return headers, tenant_id, email


def test_plans_and_default_free_subscription(client):
    headers, tenant_id, _ = auth(client, "Billing Plans")
    resp = client.get("/api/billing/plans", headers=headers)
    assert resp.status_code == 200, resp.text
    plans = {plan["key"]: plan for plan in resp.json()["plans"]}
    assert set(plans) == {"free", "pro", "enterprise"}
    assert plans["free"]["price_minor"] == 0
    assert plans["enterprise"]["limits"]["leads"] is None

    resp = client.get("/api/billing/subscription", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["tenant_id"] == tenant_id
    assert body["plan_key"] == "free" and body["status"] == "active"
    assert body["usage"]["metrics"]["leads"]["limit"] == 100
    # Unauthenticated billing reads stay closed (no demo leak).
    assert client.get("/api/billing/subscription").status_code == 401


def test_change_plan_and_cancel_audited(client):
    headers, tenant_id, _ = auth(client, "Billing Change")
    resp = client.post("/api/billing/subscription/change-plan",
                       headers=headers, json={"plan_key": "pro"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["plan_key"] == "pro"
    assert resp.json()["seats"] == 10
    assert resp.json()["usage"]["metrics"]["leads"]["limit"] == 5000

    resp = client.post("/api/billing/subscription/change-plan",
                       headers=headers, json={"plan_key": "gold"})
    assert resp.status_code == 422, resp.text

    resp = client.post("/api/billing/subscription/cancel", headers=headers,
                       json={"at_period_end": True})
    assert resp.json()["cancel_at_period_end"] is True
    with SessionLocal() as db:
        actions = [row.action for row in db.scalars(select(AuditEvent).where(
            AuditEvent.tenant_id == tenant_id))]
    assert "billing.plan_changed" in actions
    assert "billing.subscription_cancelled" in actions


def test_usage_metering_idempotent_aggregate_and_quota(client):
    headers, tenant_id, _ = auth(client, "Billing Usage")
    event = {"metric": "leads", "quantity": 40,
             "idempotency_key": "evt-1-%s" % tenant_id}
    resp = client.post("/api/billing/usage/events", headers=headers, json=event)
    assert resp.status_code == 200, resp.text
    assert resp.json()["deduplicated"] is False
    resp = client.post("/api/billing/usage/events", headers=headers, json=event)
    assert resp.json()["deduplicated"] is True  # never double-counted

    client.post("/api/billing/usage/events", headers=headers, json={
        "metric": "leads", "quantity": 10,
        "idempotency_key": "evt-2-%s" % tenant_id})
    # A previous-period event must not leak into the current aggregate.
    last_month = (datetime.now(timezone.utc).replace(day=1)
                  - timedelta(days=1)).isoformat()
    client.post("/api/billing/usage/events", headers=headers, json={
        "metric": "leads", "quantity": 999,
        "idempotency_key": "evt-old-%s" % tenant_id,
        "occurred_at": last_month})

    resp = client.get("/api/billing/usage", headers=headers)
    leads = resp.json()["metrics"]["leads"]
    assert leads == {"used": 50, "limit": 100, "remaining": 50,
                     "over_quota": False}
    resp = client.get("/api/billing/usage/quota", headers=headers,
                      params={"metric": "leads", "quantity": 51})
    assert resp.json()["allowed"] is False
    resp = client.get("/api/billing/usage/quota", headers=headers,
                      params={"metric": "leads", "quantity": 50})
    assert resp.json()["allowed"] is True

    # Enforced recording past the free quota is a typed 402, no row.
    resp = client.post("/api/billing/usage/events", headers=headers, json={
        "metric": "leads", "quantity": 51, "enforce_quota": True,
        "idempotency_key": "evt-over-%s" % tenant_id})
    assert resp.status_code == 402, resp.text
    assert resp.json()["detail"]["code"] == "quota_exceeded"
    resp = client.get("/api/billing/usage", headers=headers)
    assert resp.json()["metrics"]["leads"]["used"] == 50

    resp = client.post("/api/billing/usage/events", headers=headers, json={
        "metric": "widgets", "quantity": 1, "idempotency_key": "x"})
    assert resp.status_code == 422, resp.text


def test_usage_is_tenant_isolated(client):
    headers_a, _, _ = auth(client, "Billing Iso A")
    headers_b, _, _ = auth(client, "Billing Iso B")
    client.post("/api/billing/usage/events", headers=headers_a, json={
        "metric": "runs", "quantity": 7, "idempotency_key": "iso-1"})
    resp = client.get("/api/billing/usage", headers=headers_b)
    assert resp.json()["metrics"]["runs"]["used"] == 0
    # Same idempotency key in another tenant is its own event.
    resp = client.post("/api/billing/usage/events", headers=headers_b, json={
        "metric": "runs", "quantity": 3, "idempotency_key": "iso-1"})
    assert resp.json()["deduplicated"] is False


def test_invoice_lifecycle_tax_and_isolation(client):
    headers, tenant_id, _ = auth(client, "Billing Invoice")
    other, _, _ = auth(client, "Billing Invoice Other")
    resp = client.post("/api/billing/invoices", headers=headers, json={
        "line_items": [
            {"description": "Pro plan", "quantity": 1,
             "unit_amount_minor": 499900},
            {"description": "Extra seats", "quantity": 2,
             "unit_amount_minor": 10000}],
        "tax_rate_bps": 1800})
    assert resp.status_code == 200, resp.text
    invoice = resp.json()
    assert invoice["status"] == "draft"
    assert invoice["number"].startswith("INV-")
    assert invoice["subtotal_minor"] == 519900
    assert invoice["tax_minor"] == 93582  # 18% GST
    assert invoice["total_minor"] == 613482
    assert invoice["line_items"][1]["amount_minor"] == 20000
    invoice_id = invoice["id"]

    # Another tenant cannot see or touch it (reads as missing).
    assert client.get("/api/billing/invoices/%s" % invoice_id,
                      headers=other).status_code == 404
    assert client.post("/api/billing/invoices/%s/pay" % invoice_id,
                       headers=other).status_code == 404
    assert client.get("/api/billing/invoices",
                      headers=other).json()["invoices"] == []

    # draft -> paid directly is not a legal transition.
    resp = client.post("/api/billing/invoices/%s/pay" % invoice_id,
                       headers=headers)
    assert resp.status_code == 409, resp.text
    resp = client.post("/api/billing/invoices/%s/issue" % invoice_id,
                       headers=headers)
    assert resp.json()["status"] == "issued"
    assert resp.json()["issued_at"] is not None
    resp = client.post("/api/billing/invoices/%s/pay" % invoice_id,
                       headers=headers)
    assert resp.json()["status"] == "paid"
    assert resp.json()["paid_at"] is not None
    # paid is terminal.
    assert client.post("/api/billing/invoices/%s/void" % invoice_id,
                       headers=headers).status_code == 409

    resp = client.get("/api/billing/invoices", headers=headers,
                      params={"status": "paid"})
    assert [row["id"] for row in resp.json()["invoices"]] == [invoice_id]
    with SessionLocal() as db:
        actions = [row.action for row in db.scalars(select(AuditEvent).where(
            AuditEvent.tenant_id == tenant_id))]
    assert "billing.invoice_created" in actions
    assert "billing.invoice_paid" in actions


def test_plan_invoice_uses_subscription_plan(client):
    headers, _, _ = auth(client, "Billing Plan Invoice")
    client.post("/api/billing/subscription/change-plan", headers=headers,
                json={"plan_key": "pro"})
    resp = client.post("/api/billing/invoices/from-plan", headers=headers,
                       json={})
    assert resp.status_code == 200, resp.text
    invoice = resp.json()
    assert invoice["plan_key"] == "pro" and invoice["status"] == "issued"
    assert invoice["subtotal_minor"] == 499900
    assert invoice["total_minor"] == 499900 + 89982


def test_licence_issue_once_hashed_validate_revoke_expire(client):
    headers, tenant_id, _ = auth(client, "Billing Licence")
    resp = client.post("/api/billing/licences", headers=headers, json={
        "label": "main", "seats": 5, "valid_days": 30})
    assert resp.status_code == 200, resp.text
    issued = resp.json()
    plaintext = issued["licence_key"]
    assert plaintext.startswith("lic_")
    assert issued["seats"] == 5 and issued["expires_at"] is not None

    # Only the SHA-256 is stored; the plaintext is nowhere in the row.
    with SessionLocal() as db:
        row = db.get(Licence, issued["id"])
        assert row.key_hash == hashlib.sha256(plaintext.encode()).hexdigest()
        assert plaintext not in (row.key_hash + row.key_prefix + row.label)

    # List never shows plaintext or hash again.
    resp = client.get("/api/billing/licences", headers=headers)
    listed = resp.json()["licences"][0]
    assert "licence_key" not in listed and "key_hash" not in listed
    assert listed["key_prefix"] == plaintext[:12]

    # Validate by key alone: ok, seats, unknown, then revoked.
    resp = client.post("/api/billing/licences/validate",
                       json={"licence_key": plaintext, "seats_used": 5})
    assert resp.json()["valid"] is True
    assert resp.json()["tenant_id"] == tenant_id
    resp = client.post("/api/billing/licences/validate",
                       json={"licence_key": plaintext, "seats_used": 6})
    assert resp.json() == {"valid": False, "reason": "seats_exceeded",
                           "tenant_id": tenant_id, "plan_key": "free",
                           "seats": 5, "expires_at": issued["expires_at"],
                           "seats_used": 6}
    resp = client.post("/api/billing/licences/validate",
                       json={"licence_key": "lic_nope"})
    assert resp.json() == {"valid": False, "reason": "not_found"}

    other, _, _ = auth(client, "Billing Licence Other")
    assert client.post(
        "/api/billing/licences/%s/revoke" % issued["id"],
        headers=other).status_code == 404  # cross-tenant reads as missing
    resp = client.post("/api/billing/licences/%s/revoke" % issued["id"],
                       headers=headers)
    assert resp.json()["status"] == "revoked"
    resp = client.post("/api/billing/licences/validate",
                       json={"licence_key": plaintext})
    assert resp.json()["valid"] is False
    assert resp.json()["reason"] == "revoked"

    # Expired licence validates false with reason expired.
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    resp = client.post("/api/billing/licences", headers=headers,
                       json={"label": "old", "expires_at": past})
    expired_key = resp.json()["licence_key"]
    resp = client.post("/api/billing/licences/validate",
                       json={"licence_key": expired_key})
    assert resp.json()["valid"] is False
    assert resp.json()["reason"] == "expired"


def test_admin_console_admin_only_and_audit_logged(client, monkeypatch):
    headers, tenant_id, _ = auth(client, "Billing Admin Target")
    client.post("/api/billing/usage/events", headers=headers, json={
        "metric": "messages", "quantity": 12, "idempotency_key": "adm-1"})

    # No allowlist configured: even a tenant owner is not a platform admin.
    monkeypatch.delenv("PLATFORM_ADMIN_EMAILS", raising=False)
    assert client.get("/api/admin/tenants", headers=headers).status_code == 403
    assert client.get("/api/admin/tenants").status_code == 401

    admin, _, admin_email = admin_auth(client, monkeypatch)
    resp = client.get("/api/admin/tenants", headers=admin,
                      params={"q": "Admin Target"})
    assert resp.status_code == 200, resp.text
    rows = [row for row in resp.json()["tenants"]
            if row["tenant_id"] == tenant_id]
    assert rows and rows[0]["plan_key"] == "free"

    resp = client.get("/api/admin/tenants/%s" % tenant_id, headers=admin)
    assert resp.status_code == 200, resp.text
    detail = resp.json()
    assert detail["tenant"]["tenant_id"] == tenant_id
    assert detail["usage"]["metrics"]["messages"]["used"] == 12

    resp = client.patch("/api/admin/tenants/%s/plan" % tenant_id,
                        headers=admin,
                        json={"plan_key": "enterprise", "seats": 50})
    assert resp.status_code == 200, resp.text
    assert resp.json()["plan_key"] == "enterprise"
    assert resp.json()["seats"] == 50
    # The tenant itself sees the admin's plan change.
    resp = client.get("/api/billing/subscription", headers=headers)
    assert resp.json()["plan_key"] == "enterprise"

    resp = client.get("/api/admin/usage/overview", headers=admin)
    assert resp.status_code == 200, resp.text
    mine = [row for row in resp.json()["tenants"]
            if row["tenant_id"] == tenant_id]
    assert mine and mine[0]["usage"]["messages"] == 12
    assert resp.json()["totals"]["messages"] >= 12

    # Admin licence management for the target tenant.
    resp = client.post("/api/admin/tenants/%s/licences" % tenant_id,
                       headers=admin, json={"label": "admin-issued"})
    assert resp.status_code == 200, resp.text
    licence = resp.json()
    assert licence["licence_key"].startswith("lic_")
    assert licence["plan_key"] == "enterprise"
    resp = client.get("/api/admin/tenants/%s/licences" % tenant_id,
                      headers=admin)
    assert "licence_key" not in resp.json()["licences"][0]
    resp = client.post(
        "/api/admin/tenants/%s/licences/%s/revoke" % (tenant_id, licence["id"]),
        headers=admin)
    assert resp.json()["status"] == "revoked"

    assert client.get("/api/admin/tenants/99999999",
                      headers=admin).status_code == 404
    # A non-admin tenant owner still cannot use the console.
    assert client.patch("/api/admin/tenants/%s/plan" % tenant_id,
                        headers=headers,
                        json={"plan_key": "free"}).status_code == 403

    with SessionLocal() as db:
        events = [(row.actor, row.action) for row in db.scalars(
            select(AuditEvent).where(AuditEvent.tenant_id == tenant_id))]
    assert (admin_email, "admin.tenant_viewed") in events
    assert (admin_email, "billing.plan_changed") in events
    assert (admin_email, "billing.licence_issued") in events
    assert (admin_email, "billing.licence_revoked") in events


def test_billing_migration_idempotent(tmp_path):
    fresh = make_engine("sqlite:///%s" % (tmp_path / "billing.db"))
    # tenants table first (FK target), like an existing deployment.
    Base.metadata.create_all(bind=fresh, tables=[Base.metadata.tables["tenants"]])
    created = apply_billing_migration(fresh)
    assert set(created) == {"tenant_subscriptions", "billing_usage_events",
                            "invoices", "invoice_line_items", "licences"}
    assert apply_billing_migration(fresh) == []  # second run: no-op
    # And against the live test database it is already a no-op.
    assert apply_billing_migration(engine) == []


def test_admin_allowlist_is_case_insensitive(client, monkeypatch):
    headers, _, email = auth(client, "Billing Admin Case")
    monkeypatch.setenv("PLATFORM_ADMIN_EMAILS",
                       " someone@example.com , %s " % email.upper())
    assert client.get("/api/admin/tenants", headers=headers).status_code == 200
    os.environ.pop("PLATFORM_ADMIN_EMAILS", None)


@pytest.mark.parametrize("path", ["/api/admin/usage/overview",
                                  "/api/admin/tenants/1",
                                  "/api/admin/tenants/1/licences",
                                  "/api/admin/tenants/1/invoices"])
def test_admin_endpoints_reject_anonymous(client, path):
    assert client.get(path).status_code == 401
