# Release notes — production sprint (M-PROD-01 … M-PROD-12)

Base: `platform-foundation` at `b8c3be71` (29 Dec 2026).
Verification on that base: `pytest -q` → **790 passed, 1 skipped**;
`ruff check app tests` → **clean**. Counts are from that exact commit;
re-run both after any later merge before quoting them.

Live state reported by the deploy owner (not re-verified here): the demo
at demo.softwarehub.tech serves `b8c3be71`, all 30 industry packs are
enabled, `/healthz` returns 200, and healthcare onboarding Activate was
verified end to end (P1).

## What shipped in the sprint

- Voice tool records: `POST /api/voice/visit` and
  `POST /api/voice/handover` write real tenant-scoped records with
  idempotency (#92).
- Pack-aware demo surface: `?pack=` / `X-Pack` on bootstrap, KPIs, agents,
  departments, company workforce/overview and industry-demo, with
  services, about copy, pack-scoped recent activity and KPI aliases
  (`leads_total` real count, `revenue_amount` won-lead sum or `null`,
  never a fabricated 0) (#93, #105, #107, #110).
- PostgreSQL: psycopg driver, idempotent migration runner, and
  ENABLE+FORCE row-level security on all tenant tables (#91, #96).
- Google Calendar + Gmail connectors: per-tenant OAuth, honest
  `not_connected` / `dry_run` without credentials (#95).
- Onboarding activation API: only the organisation name is compulsory;
  first activation after register reports `activated`, a repeat reports
  `already_active` (#97, #109).
- Production hardening: per-token/per-tenant rate limiting, security
  headers, `X-Request-ID` with redacted JSON logs, `/healthz` + `/readyz`,
  logout revokes only the presented token (#98).
- Outreach router: WhatsApp (opt-in compulsory), Gmail (per-tenant),
  Telegram; honest per-channel status and idempotent send records (#99).
- Automation loop: follow-up cadence day 1/3/7/14, missed-call rescue,
  no-show reminders, daily owner report, CRM duplicate flagging (#100).

## Known limitations / caveats

Read these before promising anything to a customer.

1. **Rate limits and token revocation are database-backed (M-PROD-13).**
   Counters (`rate_limit_buckets`) and logout revocations
   (`revoked_tokens`, SHA-256 only) live in the app database, so they
   survive restarts and are shared across instances on SQLite and
   Postgres. Failure behaviour is asymmetric on purpose: rate limiting
   fails open if the store errors, revocation checks fail closed
   (401), and a logout that cannot persist errors instead of faking
   success. These are global auth tables without `tenant_id` (buckets
   exist before tenant resolution), so they sit outside the tenant
   RLS policies; only `app.auth_store` touches them. Every counted
   `/api/` request now writes one counter row update per bucket.
   The CSP header is deliberately conservative.
2. **WhatsApp/Telegram credentials can be deployment-shared.** Per-tenant
   overrides (`<NAME>_TENANT_<id>`) exist, but without them every tenant
   sends through the deployment-level credentials. The status endpoint
   shows the credential source; check it before onboarding a tenant.
3. **Instagram DM and LinkedIn are `not_available`.** There is no
   official permission/API path wired, and no unofficial automation is
   used. The router records the attempt and returns 409 honestly.
4. **Google consent is untested live.** Calendar event creation and
   Gmail sending are mocked in tests; no real Google consent flow,
   event or email has been exercised. Refresh tokens persist through
   the single-instance env pattern, and a crash after a Gmail send but
   before recording could resend on retry.
5. **No live PostgreSQL smoke test yet.** RLS and the migration runner
   are unit-tested; they have not run against a real Postgres in
   production shape. The app must connect as a `NOSUPERUSER
   NOBYPASSRLS` role; the owner role is only for migrations.
6. **The migration runner is not auto-wired.** Container start does not
   run it. `python -m app.migrations.runner` is an explicit deploy step
   (see RUNBOOK.md), run as the owner role for Postgres.
7. **Outreach/automation records live in `event_outbox` payload JSON,**
   not dedicated tables. Fine at pilot scale; a dedicated table (plus
   joining RLS) is the scale follow-up.
8. **Real sends are not live-exercised.** Outreach and automation sends
   are tested against fakes/mocks; without credentials they record an
   honest `dry_run`. First live send per channel needs a supervised
   check.
9. **The scheduler does not start itself.** `python -m app.scheduler`
   must be run from cron/systemd (see RUNBOOK.md). The daily owner
   report defaults to 20:00 Asia/Kolkata per tenant unless
   `OWNER_REPORT_TZ` overrides it, and needs `OWNER_REPORT_RECIPIENT`
   or it records a dry run.
10. **LiveKit voice needs one live check.** The named-agent token and
    worker behaviour are unit-tested without the LiveKit SDK in CI;
    TTS voice selection and room metadata need verification on the
    deployed worker. The voice record POSTs are unauthenticated today;
    worker authentication is a separate ticket.
11. **Demo copy is not marketing-approved.** Per-pack services/about
    text is derived from pack configuration for the demo surface; get
    it reviewed before using it in customer-facing material.
12. **Visit records from voice are workflow records,** not `site_visits`
    rows, and `agent_id`/`lead_id` sit in payload metadata rather than
    dedicated columns.

## Operating

Deploy, rollback, backup/restore, scheduler, environment variables and
health checks: [RUNBOOK.md](RUNBOOK.md). Postgres specifics:
[POSTGRES_MIGRATION.md](POSTGRES_MIGRATION.md).


## Gemini Live streaming (M-PROD-15)

`POST /api/agents/{id}/ask/stream` streams NDJSON audio/text/done
events from a Gemini Live session (`GEMINI_LIVE_MODEL`, default
`gemini-live-1`; key from `GEMINI_API_KEY`, server-side only, never
logged or sent to the client). Requires `google-genai>=3.0.0`.
Missing key/package/model or a Live failure returns one NDJSON
`error` event with a `/ask` fallback hint, never a 5xx. Optional
`history` (max 12 turns) is accepted by both `/ask` and
`/ask/stream`, sanitized, and never persisted. Real time-to-first-
audio has not been measured live yet.
