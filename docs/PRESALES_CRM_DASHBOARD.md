# Presales CRM write-back + sales dashboard (P4 items 8+9)

Backend only. No UI (`web/**` / `web-next/` untouched), no external
sends, no customer contact.

## Item 8 — CRM integration

Every call, chat and outcome is written to the internal CRM first:

- `app/presales/crm.py::record_activity` (wrappers `record_call`,
  `record_chat`, `record_outcome`) writes one `crm_activities` row,
  an `audit_events` row (`action=crm_activity`) and an `event_outbox`
  row (`kind=crm_activity`), then enqueues one `crm_outbox` row for
  external write-back. Caller commits.
- Idempotency: `(tenant_id, idempotency_key)` is unique; a replay
  returns the original rows with `created=False` and writes nothing.
- Tenant boundary: a lead/agent id from another tenant is "not found"
  (404 at the API), never a permission leak.
- External CRM adapters are **not** in this package — they belong to
  `app/integrations/**`. This package defines the provider interface
  (`CrmProvider.push(activity, idempotency_key) -> external_id`) and
  the queue only. With no provider named, outbox rows are honestly
  `not_connected`; `POST /api/presales/crm/drain` reports that and
  sends nothing. `drain_outbox(db, tenant_id, provider=...)` retries
  with exponential backoff (2^attempts minutes), reuses the same
  idempotency key on every attempt, and marks rows `dead` after
  `MAX_ATTEMPTS` (5) failures with `last_error` kept.
- LangGraph is not a declared dependency and was not added; the flow
  is a plain graph-interface style sequence (validate -> write ->
  audit -> enqueue -> drain), noted as a deviation from any
  graph-runtime assumption.

API (authenticated, tenant-scoped via the existing `resolve_tenant`):

- `POST /api/presales/crm/activities` — kinds: call, chat, outcome,
  visit, note, status. 201 with `created` flag; bad kind 422.
- `GET /api/presales/crm/activities?lead_id=&kind=&limit=&offset=`
- `GET /api/presales/crm/sync-status` — `connected` flag + counts.
- `POST /api/presales/crm/drain` — not-connected report (see above).

## Item 9 — Sales dashboard view-model

`GET /api/presales/dashboard?days=30` (1-365) returns one payload:

- `pipeline`: counts for every lead status stage (zero-filled),
  total, new-in-window, won/lost, `win_rate` (`null` when no decided
  leads — never a fabricated 0%).
- `site_visits`: counts by status, total, booked-in-window, upcoming
  scheduled, `completion_rate` / `no_show_rate` (`null` when no
  decided visits).
- `agent_performance`: per-agent calls/chats/outcomes/visits/notes/
  status-changes in the window, last activity time, plus
  `unattributed_activities`.
- `crm_sync`: outbox counts + honest `connected` flag.
- Each section carries `empty` + `message`; the top level carries
  `empty` when the tenant has no leads, visits or agents yet.

All aggregates are tenant-scoped counts of stored rows; nothing is
estimated or seeded.

## Dependencies / notes

- New tables `crm_activities`, `crm_outbox` are registered in
  `RLS_TENANT_TABLES` (`app/db.py`) and in
  `app.migrations.postgres_rls._register_all_models`, so Postgres RLS
  covers them like every other tenant table. Note open PR #167 also
  touches `postgres_rls.py` (mcp tables) — merge order may need a
  one-line union there. Open PR #168 touches `app/db.py`/`app/main.py`
  (RLS union / router wiring) — same mechanical union on rebase.
- Wiring external CRM providers (HubSpot/Zoho/etc. adapters already
  under `app/integrations/**`) into `drain_outbox` is a follow-up
  outside this ticket's fence; until then sync status stays
  `not_connected`, which is the truth.
