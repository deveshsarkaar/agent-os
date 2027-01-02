# Observability & ops (M5)

App-level only. Adapter-level structured events / secret redaction /
metrics hooks are PR #140 (`feat/adapter-observability`) — not duplicated
here.

## Existed before M5

- `app/observability.py` HardeningMiddleware: X-Request-ID, security
  headers, DB-backed rate limits, one redacted JSON access-log line per
  HTTP response (`agentos.http`).
- `app/reports/*`: daily report, business digest, revenue metrics.
- `AuditEvent` rows written across the app (no export API).

## Added in M5 (`app/ops/`)

| Piece | Where | Notes |
|---|---|---|
| JSON log formatter + correlation | `logging_ext.py` | `JsonFormatter`, contextvars `bind_context(request_id, tenant_id)`, `configure_json_logging()`; secrets (via `app.observability.redact`) **and** PII keys (email/phone/aadhaar/pan/otp/…) plus email/phone-shaped strings redacted. Middleware binds request/tenant context per request. |
| Metrics registry | `metrics.py` | In-process counters/gauges/histograms, thread-safe, no new dependency. Middleware records `http_requests_total` (method × status-class), `http_request_duration_seconds`, `http_errors_total`. No tenant/user labels (no cross-tenant leak, low cardinality). Per-process numbers. |
| Error alerts | `alerts.py` | `AlertRule` threshold/window/cooldown, `AlertEngine` dedupe, sink interface: `LogSink`, `WebhookStubSink` (records; POSTs only via injected poster — no endpoint invented, no secret logged). Default rules: `http_5xx_burst` (5/300s, critical, wired in middleware), `task_failure_burst` (5/600s, not yet wired to task failure path). |
| Daily ops digest | `digest.py` | Tenant-scoped: failed tasks (current snapshot — `TaskRun` has no `created_at`), failed runs today, approvals pending, queue depth by status, runs/audit activity today + top audit actions, reuses `app.reports.daily`. Plain-text rendering included. |
| Audit export API | `audit_export.py`, `routes.py` | Tenant resolved from authenticated membership (`app.security.resolve_tenant`); forged `X-Tenant-Id` falls back to caller's own tenant. Paginated (limit ≤ 1000), `date_from`/`date_to`/`action`/`actor` filters, JSON or CSV (formula-injection guarded), meta/actor/target secret+PII redacted. |

## Flow runs (2F)

Every real-estate (`/api/realestate/*`) and presales (`/api/presales/*`)
flow run through the routes' `_call` choke points is recorded by
`app/ops/flow_observability.py`: one structured JSON log line
(`agentos.flow`, codes only, no payload/PII), `flow_runs_total{flow,outcome}`
+ `flow_run_duration_seconds{flow}` metrics (plus `flow_failures_total{flow}`
on failure; no tenant labels), and on failure a queued `flow_failure` alert
(threshold 1) into the alert engine — delivery stays the sink's job, nothing
is sent by the flow code. Recent runs (bounded ring, per-process) are the
view-model at `GET /api/ops/flow-runs?outcome=success|failure`, with an
honest `empty_reason` when nothing has run. Durable history remains
`AuditEvent` rows.

## Endpoints (all bearer-authenticated)

- `GET /api/ops/metrics` — JSON metrics snapshot.
- `GET /api/ops/alerts` — recent fired alerts + rule definitions.
- `GET /api/ops/flow-runs` — recent flow runs incl. failures (2F).
- `GET /api/ops/digest?day=YYYY-MM-DD` — ops digest incl. metrics snapshot + recent alerts.
- `GET /api/ops/audit/export?format=json|csv&date_from=&date_to=&action=&actor=&limit=&offset=`

Wiring: `app/main.py` +2 lines (router include, flagged per ticket);
`app/observability.py` middleware hook records metrics/alerts/context
and never breaks traffic on failure.

## Out of scope / follow-ups

- Real webhook delivery (URL from secret store, retries, signing).
- Prometheus text exposition / multi-process aggregation.
- Wiring `task_failure_burst` into the orchestrator failure path.
- Log shipping/retention, tracing (OpenTelemetry), alert acknowledgement.
- Scheduling/sending the daily ops digest (builder + API only).
