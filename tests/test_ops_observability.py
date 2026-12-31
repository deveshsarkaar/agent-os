"""M5 ops: JSON logs, metrics, alerts, ops digest, audit export.

Tenant isolation is the hard requirement: tenant A must never export
tenant B's audit rows, including with a forged X-Tenant-Id header.
No live network (webhook sink is a stub with an injected poster).
"""
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.db import SessionLocal
from app.models import Approval, AuditEvent, TaskRun, WorkflowRun
from app.ops.alerts import AlertEngine, AlertRule, WebhookStubSink
from app.ops.audit_export import query_audit, to_csv
from app.ops.digest import build_ops_digest
from app.ops.logging_ext import (JsonFormatter, bind_context,
                                 clear_context, redact_pii)
from app.ops.metrics import MetricsRegistry


def register(client, company="Ops Co"):
    email = "ops-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": company, "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return {"Authorization": "Bearer " + body["token"]}, body["tenant_id"]


def seed_audit(tenant_id, action="thing.done", actor="api", meta=None,
               created_at=None, target="t1"):
    with SessionLocal() as db:
        event = AuditEvent(
            tenant_id=tenant_id, actor=actor, action=action, target=target,
            meta=json.dumps(meta or {}),
            created_at=created_at or datetime.now(timezone.utc))
        db.add(event)
        db.commit()
        return event.id


# ------------------------------------------------------------- JSON logs
def test_json_formatter_correlation_and_redaction():
    tokens = bind_context(request_id="req-123", tenant_id=7)
    try:
        record = logging.LogRecord(
            "agentos.test", logging.INFO, __file__, 1,
            "hello user@example.com call 9876543210", (), None)
        record.fields_extra = {"api_key": "sk-live-123",
                               "email": "a@b.com", "note": "ok"}
        record.api_key = "sk-live-123"
        payload = json.loads(JsonFormatter().format(record))
    finally:
        clear_context(tokens)
    assert payload["request_id"] == "req-123"
    assert payload["tenant_id"] == 7
    assert payload["level"] == "INFO"
    blob = json.dumps(payload)
    assert "sk-live-123" not in blob
    assert "user@example.com" not in blob and "9876543210" not in blob
    assert "a@b.com" not in blob


def test_redact_pii_nested_and_non_mutating():
    original = {"phone": "9876543210", "nested": {"password": "x",
                                                   "keep": 1},
                "msg": "mail me at x@y.in"}
    out = redact_pii(original)
    assert out["phone"] == "[redacted]"
    assert out["nested"] == {"password": "[redacted]", "keep": 1}
    assert "x@y.in" not in out["msg"]
    assert original["phone"] == "9876543210"  # input untouched


# ---------------------------------------------------------------- metrics
def test_metrics_registry_counters_gauges_histograms():
    registry = MetricsRegistry()
    registry.inc("hits", {"method": "GET"})
    registry.inc("hits", {"method": "GET"}, 2)
    registry.inc("hits", {"method": "POST"})
    registry.set_gauge("queue", 3)
    for value in (0.01, 0.2, 3.0):
        registry.observe("latency", value)
    snap = registry.snapshot()
    counters = {(c["name"], tuple(sorted(c["labels"].items()))): c["value"]
                for c in snap["counters"]}
    assert counters[("hits", (("method", "GET"),))] == 3
    assert counters[("hits", (("method", "POST"),))] == 1
    assert snap["gauges"][0]["value"] == 3
    hist = snap["histograms"][0]
    assert hist["count"] == 3 and hist["sum"] == pytest.approx(3.21)
    assert hist["buckets"][-1] == {"le": "+Inf", "count": 3}
    assert [b["count"] for b in hist["buckets"]] == sorted(
        b["count"] for b in hist["buckets"])  # cumulative


def test_metrics_endpoint_requires_auth_and_counts_requests(client):
    assert client.get("/api/ops/metrics").status_code == 401
    headers, _ = register(client)
    client.get("/healthz")
    resp = client.get("/api/ops/metrics", headers=headers)
    assert resp.status_code == 200, resp.text
    names = {c["name"] for c in resp.json()["counters"]}
    assert "http_requests_total" in names
    # No tenant/user labels anywhere in the snapshot.
    blob = json.dumps(resp.json())
    assert "tenant" not in blob


# ----------------------------------------------------------------- alerts
def test_alert_threshold_window_cooldown_dedupe():
    sink = WebhookStubSink()
    engine = AlertEngine(
        rules=[AlertRule("boom", threshold=3, window_seconds=60,
                         cooldown_seconds=300)], sinks=[sink])
    assert engine.record("boom", now=1000.0) is None
    assert engine.record("boom", now=1010.0) is None
    fired = engine.record("boom", now=1020.0,
                          detail={"api_key": "sk-secret"})
    assert fired is not None and fired.count == 3
    # Cooldown dedupe: more events do not re-fire.
    assert engine.record("boom", now=1030.0) is None
    assert len(sink.sent) == 1
    assert "sk-secret" not in json.dumps(sink.sent)
    # After cooldown + fresh window events, it fires again.
    assert engine.record("boom", now=2000.0) is None
    assert engine.record("boom", now=2010.0) is None
    assert engine.record("boom", now=2020.0) is not None
    assert len(sink.sent) == 2
    with pytest.raises(KeyError):
        engine.record("nope")


def test_alert_window_expiry_and_webhook_poster():
    posted = []
    sink = WebhookStubSink(url="https://example.invalid/hook",
                           poster=lambda url, payload: posted.append(
                               (url, payload)))
    engine = AlertEngine(
        rules=[AlertRule("slow", threshold=2, window_seconds=10,
                         cooldown_seconds=0)], sinks=[sink])
    assert engine.record("slow", now=0.0) is None
    assert engine.record("slow", now=100.0) is None  # first expired
    assert engine.record("slow", now=105.0) is not None
    assert posted and posted[0][1]["rule"] == "slow"


def test_alerts_endpoint_lists_rules(client):
    headers, _ = register(client)
    resp = client.get("/api/ops/alerts", headers=headers)
    assert resp.status_code == 200
    assert {r["name"] for r in resp.json()["rules"]} >= {"http_5xx_burst"}


# ------------------------------------------------------------ audit export
def test_audit_export_tenant_isolation_and_forged_header(client):
    headers_a, tenant_a = register(client, "Tenant A")
    headers_b, tenant_b = register(client, "Tenant B")
    seed_audit(tenant_a, action="a.only", meta={"note": "for-a"})
    seed_audit(tenant_b, action="b.only", meta={"note": "for-b"})

    resp = client.get("/api/ops/audit/export", headers=headers_a)
    assert resp.status_code == 200, resp.text
    actions = {e["action"] for e in resp.json()["events"]}
    assert "a.only" in actions and "b.only" not in actions
    assert all(e["tenant_id"] == tenant_a for e in resp.json()["events"])

    # Forged header naming tenant B: still only A's rows come back.
    forged = dict(headers_a, **{"X-Tenant-Id": str(tenant_b)})
    resp = client.get("/api/ops/audit/export", headers=forged)
    assert resp.status_code == 200
    assert resp.json()["tenant_id"] == tenant_a
    assert "b.only" not in {e["action"] for e in resp.json()["events"]}

    # And B sees its own, not A's.
    resp = client.get("/api/ops/audit/export", headers=headers_b)
    assert "b.only" in {e["action"] for e in resp.json()["events"]}
    assert "a.only" not in {e["action"] for e in resp.json()["events"]}
    assert client.get("/api/ops/audit/export").status_code == 401


def test_audit_export_pagination_filters_dates_and_redaction(client):
    headers, tenant_id = register(client)
    now = datetime.now(timezone.utc)
    for i in range(5):
        seed_audit(tenant_id, action="bulk", target="t%d" % i,
                   created_at=now - timedelta(minutes=i))
    seed_audit(tenant_id, action="secret.thing",
               meta={"api_key": "sk-live-999", "email": "x@y.in"},
               actor="owner@example.com", created_at=now)
    seed_audit(tenant_id, action="old", created_at=now - timedelta(days=30))

    page1 = client.get("/api/ops/audit/export?action=bulk&limit=2&offset=0",
                       headers=headers).json()
    page2 = client.get("/api/ops/audit/export?action=bulk&limit=2&offset=2",
                       headers=headers).json()
    assert page1["total"] == 5 and len(page1["events"]) == 2
    assert {e["id"] for e in page1["events"]}.isdisjoint(
        e["id"] for e in page2["events"])

    recent = client.get(
        "/api/ops/audit/export?date_from=%s" % (
            (now - timedelta(days=1)).isoformat().replace("+", "%2B")),
        headers=headers).json()
    assert "old" not in {e["action"] for e in recent["events"]}

    secret = client.get("/api/ops/audit/export?action=secret.thing",
                        headers=headers).json()["events"][0]
    assert secret["meta"]["api_key"] == "[redacted]"
    assert secret["meta"]["email"] == "[redacted]"
    assert "owner@example.com" not in json.dumps(secret)

    bad = client.get("/api/ops/audit/export?format=xml", headers=headers)
    assert bad.status_code == 422
    bad = client.get("/api/ops/audit/export?date_from=nope", headers=headers)
    assert bad.status_code == 422


def test_audit_export_csv_and_formula_guard(client):
    headers, tenant_id = register(client)
    seed_audit(tenant_id, action="csv.thing", target="=SUM(A1:A9)")
    resp = client.get("/api/ops/audit/export?format=csv&action=csv.thing",
                      headers=headers)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    lines = resp.text.strip().splitlines()
    assert lines[0] == "id,tenant_id,actor,action,target,meta,created_at"
    assert "'=SUM(A1:A9)" in lines[1]
    assert int(resp.headers["x-total-count"]) >= 1


def test_query_audit_unit_scoped():
    with SessionLocal() as db:
        rows, total = query_audit(db, tenant_id=999999)
    assert rows == [] and total == 0
    assert to_csv([]).startswith("id,tenant_id")


# -------------------------------------------------------------- ops digest
def test_ops_digest_counts_and_isolation(client):
    headers, tenant_id = register(client)
    _, other_tenant = register(client, "Other")
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        run = WorkflowRun(tenant_id=tenant_id, workflow_key="w",
                          status="failed",
                          idempotency_key="ops-%s" % uuid.uuid4().hex,
                          created_at=now)
        other = WorkflowRun(tenant_id=other_tenant, workflow_key="w",
                            status="failed",
                            idempotency_key="ops-%s" % uuid.uuid4().hex,
                            created_at=now)
        db.add_all([run, other])
        db.flush()
        db.add_all([
            TaskRun(run_id=run.id, tenant_id=tenant_id, step="s1",
                    status="queued",
                    idempotency_key="ops-t-%s" % uuid.uuid4().hex),
            TaskRun(run_id=run.id, tenant_id=tenant_id, step="s2",
                    status="failed",
                    idempotency_key="ops-t-%s" % uuid.uuid4().hex),
            Approval(tenant_id=tenant_id, run_id=run.id, status="pending",
                     created_at=now),
        ])
        db.commit()
    seed_audit(tenant_id, action="digest.thing", created_at=now)

    with SessionLocal() as db:
        digest = build_ops_digest(db, tenant_id)
    assert digest["errors"] == {"failed_tasks_current": 1,
                                "failed_runs_today": 1}
    assert digest["approvals_pending"] == 1
    assert digest["queue_depth"] == 1
    # background worker may claim queued -> running; depth is the invariant
    assert digest["queue_by_status"]["queued"] + digest["queue_by_status"]["running"] == 1
    assert digest["tenant_activity"]["workflow_runs_today"] == 1
    assert digest["tenant_activity"]["audit_events_today"] >= 1
    assert digest["daily_report"]["day"] == digest["date"]
    assert "Ops digest" in digest["text"]

    resp = client.get("/api/ops/digest", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["tenant_id"] == tenant_id
    assert "metrics" in resp.json() and "recent_alerts" in resp.json()
    assert client.get("/api/ops/digest?day=nope",
                      headers=headers).status_code == 422
    assert client.get("/api/ops/digest").status_code == 401
