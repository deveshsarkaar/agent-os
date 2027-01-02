# Real-estate runbook — daily ops, production drill, provider-down

Operator procedures for a real-estate tenant (builder / broker /
channel-partner / rental / NRI desk). General deploy, rollback, logs
and scheduler procedures live in `docs/RUNBOOK.md`; Postgres cutover
in `docs/POSTGRES_CUTOVER_RUNBOOK.md`; journey states in
`docs/REALESTATE_JOURNEYS.md`. This file is the real-estate slice:
what to check daily, how to rehearse backup/restore + migration
before you need them, and what the system honestly says when Gemini
or WhatsApp is down.

Golden rules, same everywhere: never paste a key/token into chat,
git or logs; never claim a message was sent or a number is real
unless a stored row / provider response proves it; a `null` KPI
means "no data yet", never a fabricated zero.

## Daily checks (5 minutes)

```bash
curl -sS "$BASE/healthz"    # liveness, expect 200
curl -sS "$BASE/readyz"     # readiness + DB, 200 ready / 503 not
curl -sS "$BASE/api/kpis"   # today's leads / visits / approvals
```

Authenticated, tenant-scoped (bearer token + `X-Tenant-Id`):

- `GET /api/realestate/journeys` — catalog; `dead_ends` must be `[]`.
  A non-empty list is a bug: file it, do not work around it by
  editing rows by hand.
- `GET /api/realestate/journeys/kpis` — per-journey KPIs from stored
  rows. A rate with a zero denominator is `null` + `empty_reason`.
  Report it as "no data yet", never as 0%.
- `GET /api/outreach/status` — channel capability. WhatsApp
  `delivery_state: "not_connected"` means credentials are missing:
  nothing can be sent until they are configured (see below).
- `GET /api/outreach/sends` — recent send records with honest
  `delivery_state` (`sent` / `not_connected` / `dry_run` / `failed`)
  and `retryable`. This list, not memory, is the proof of sending.
- Scheduler: follow-ups, visit reminders and the owner report only
  happen if `python -m app.scheduler` is scheduled (RUNBOOK
  "Automation scheduler"). No schedule = no reminders, silently.

## Production drill — backup, restore, migration dry-run

Rehearse on a **local/test copy**, before every schema-touching
deploy and at least monthly. The drill never reads `DATABASE_URL`,
never overwrites an existing file, and restores only into a fresh
scratch file:

```bash
# 1. Copy the pilot SQLite file out (RUNBOOK "Backup and restore"),
#    or point --source at any local/test .db copy. Never drill
#    against the only live copy in place.
python -m app.ops.production_drill \
    --source /path/to/app-copy.db \
    --workdir /path/to/drill-scratch   # must not hold old drill files
# expect JSON with "ok": true, exit code 0
```

What it proves, in order:

1. **Backup** — SQLite online backup + `.sha256` sidecar + row-count
   manifest (`drill-backup.db*` in the workdir).
2. **Restore** — checksum verified, restored into
   `drill-restored.db`, `PRAGMA integrity_check` = ok, every table's
   row count matches the manifest. A corrupt/tampered backup is
   refused before anything is written.
3. **Migration dry-run** — the existing dry-runs, writing nothing:
   cutover plan (source counts/checksums vs the restored copy;
   unknown tables are a drill failure, they would be silently
   dropped by a real cutover) and `app.migrations.runner --dry-run`
   semantics (SQLite: honest no-op; on Postgres it prints the
   planned RLS DDL).

Failure handling: exit 1 + JSON `{"ok": false, "error": ...}`.
Read the error, fix the cause, re-run into a **fresh** workdir —
the drill deliberately refuses to reuse yesterday's backup file.
Record the date + result with the release notes; an unrecorded
drill did not happen.

Postgres is a different drill (pg_dump/pg_restore into a scratch
database): `deploy/backup_restore_drill.py`, procedure in
`docs/POSTGRES_CUTOVER_RUNBOOK.md` Phase 5. Do not point the SQLite
drill at a Postgres dump; it refuses and names that drill.

Real restore (not a drill) follows RUNBOOK "Backup and restore":
stop only this stack, put the verified file back, start, verify
`/healthz` + `/readyz` + `/api/kpis`. Never `docker compose down -v`.

## Migration dry-run before a schema/RLS change

```bash
$COMPOSE exec api python -m app.migrations.runner --status   # check only
$COMPOSE exec api python -m app.migrations.runner --dry-run  # planned DDL
# apply only after backup + drill above, as the owner role on Postgres:
$COMPOSE exec api python -m app.migrations.runner
```

SQLite → Postgres data move: cutover CLI defaults to dry-run;
`--execute` is the only writing mode, destination must start empty,
counts + checksums verified inside the transaction before commit
(`docs/POSTGRES_CUTOVER_RUNBOOK.md` Phases 0–4). Rehearse Phase 0 on
a copy days before the window, not during it.

## When Gemini is down

Agent ask (`POST /api/agents/{id}/ask` and `/ask/stream`) never
fakes a Gemini answer. Every response carries:

| Field | Values | Meaning |
|---|---|---|
| `source` | `gemini` / `fallback` | who wrote the text |
| `gemini_status` | `ok` / `not_connected` / `unavailable` | key missing vs Gemini reached-but-failed |
| `audio_status` | `ok` / `not_connected` / `unavailable` | TTS state; `audio_base64: null` when not ok |

- `not_connected`: no `GEMINI_API_KEY` configured. Text still
  returns (deterministic fallback from real tenant counts), no
  audio. Fix = configure the key on the server (RUNBOOK "Rotating
  a key"), never in chat/git.
- `unavailable`: key set, Gemini erroring/rate-limited after the
  model fallback chain. Fallback text + null audio is the honest
  degraded mode; leads/visits data is unaffected. Wait and retry;
  check provider quota/status before rotating keys.
- Tell the customer "AI voice is degraded, data is safe" — never
  present fallback text as a live AI answer.

## When WhatsApp is down

Sends go through `POST /api/outreach/send` (opt-in required,
approved template outside the 24-hour window). Records land in
`GET /api/outreach/sends`:

| `delivery_state` | Meaning | Operator action |
|---|---|---|
| `sent` | provider accepted; `provider_id` recorded | none |
| `not_connected` | credentials missing/incomplete; **nothing attempted** | configure tenant/deployment Wabridge or WhatsApp Cloud credentials on the server |
| `dry_run` | demo tenant; never sends | use a real tenant |
| `failed` + `retryable: true` | provider down / 429 / 5xx after bounded retries (3 attempts) | wait, then re-send with a **new** idempotency key |
| `failed` + `retryable: false` | provider refused (bad number, template, auth) | fix the cause; blind retry will fail again |

There is deliberately **no `queued` state**: message bodies are
never stored (hash only), so nothing can be auto-retried later.
Claiming "queued" would be a fake promise. A failed send needs a
human/caller re-send; the record proves it did not go.

## Rate limits

Per-token and per-tenant limits protect the whole `/api/` surface
(429 + `Retry-After`; health probes exempt). Provider-spending
POSTs — agent ask/ask-stream and outreach send — have a tighter
per-tenant bucket (`RATE_LIMIT_EXPENSIVE_PER_WINDOW`, default
60/min) so one tenant's loop cannot burn Gemini/WhatsApp quota for
everyone. A 429 means "slow down and retry after `Retry-After`
seconds", not "the system is down". Tighten/loosen via env
(`docs/RUNBOOK.md` env table / `app/observability.py`); never
disable limits in production to make a demo pass.

## Escalation checklist

1. `/healthz` ok but `/readyz` failing → database first, app second.
2. Journeys `dead_ends` non-empty, KPI suddenly fabricated-looking,
   or a send record missing → stop, capture the exact response,
   file it with tenant id + timestamp; do not hand-edit rows.
3. Provider down (Gemini/WhatsApp) → degraded-mode message above;
   data entry (leads, visits, units, commissions) keeps working.
4. Anything involving money, customer contact, or a live
   site/container change → owner approval first, always.
