# Runbook — AI Workforce OS

Operational procedures for the pilot deployment. Every check below has the
exact command to run. Two compose shapes exist in this repo:

- Root stack: `docker-compose.yml` — app + PostgreSQL, app on
  `127.0.0.1:8080`.
- Pilot stack: `deploy/demo.compose.yml` — single app container with a
  SQLite database on the `appdata` volume, app on `127.0.0.1:8090`.

Pick one per host and use its commands consistently. Examples below use the
pilot stack (`-f deploy/demo.compose.yml`, port 8090); for the root stack
drop the `-f` flag and use port 8080. In both cases the app binds loopback
only and sits behind the host's existing reverse proxy — never expose the
container port directly, and never stop, restart or edit another site,
container, DNS record or certificate on the host.

Set these once per shell session so the commands below copy-paste cleanly:

```bash
cd /path/to/agent-os          # the checkout on the server
export COMPOSE="docker compose -f deploy/demo.compose.yml"
export BASE="http://127.0.0.1:8090"
```

## Health and KPI checks

Liveness — process is up and answering:

```bash
curl -sS "$BASE/api/health"
# expect: {"status":"ok","version":"...","environment":"..."}
```

Readiness — process can reach its database:

```bash
curl -sS "$BASE/api/ready"
# expect: {"status":"ready","database":"ok"}
```

KPIs — today's leads, visits booked, approvals waiting (counted from stored
rows; `null` means "no data yet", never a fabricated zero):

```bash
curl -sS "$BASE/api/kpis"
```

Container state, including the built-in healthcheck status:

```bash
$COMPOSE ps
docker inspect --format '{{.State.Health.Status}}' "$($COMPOSE ps -q api)"
```

If `/api/health` answers but `/api/ready` fails, the app is up and the
database is not: check the database volume/service and the app logs (below)
before restarting anything.

## Deploy

Deploys are from a reviewed commit on the deployment branch; the platform
owner merges, deploys never merge.

```bash
cd /path/to/agent-os
git fetch origin
git checkout <branch-or-tag-to-deploy>
git pull --ff-only
$COMPOSE up -d --build
curl -sS "$BASE/api/health"
curl -sS "$BASE/api/ready"
curl -sS "$BASE/api/kpis"
$COMPOSE ps
```

Notes:

- `.env` must exist beside the compose file with the required variable
  names set (see the README list); values never go in git or chat.
- The build only replaces this stack's containers. Data survives in the
  named volume (`appdata` for the pilot stack, `pgdata` for the root
  stack) because `up -d --build` does not remove volumes.
- Record the deployed commit before and after: `git rev-parse --short HEAD`.
  You need the previous value for rollback.

## Rollback

Roll back to the previous known-good commit and rebuild. Do not use
`down -v`: the `-v` flag deletes the data volume.

```bash
cd /path/to/agent-os
git rev-parse --short HEAD        # what is running now
git checkout <previous-good-commit>
$COMPOSE up -d --build
curl -sS "$BASE/api/health"
curl -sS "$BASE/api/ready"
curl -sS "$BASE/api/kpis"
```

If the bad deploy must come off the air immediately while you investigate,
stop only this stack (data volume is kept):

```bash
$COMPOSE down
# later, to bring it back:
$COMPOSE up -d --build
curl -sS "$BASE/api/health"
```

Schema note: the pilot creates tables on startup (`init_db`) and has no
migration framework yet. A rollback across a schema change can therefore
leave new columns/tables behind; that is normally harmless for SQLite/
PostgreSQL reads, but check the release notes of the commit you are rolling
back from before assuming so.

## Where logs live

There is no log file inside the container; the app writes to stdout/stderr
(uvicorn access and error logs) and Docker captures it.

```bash
$COMPOSE logs --tail=200 api          # last 200 lines
$COMPOSE logs -f api                  # follow live (Ctrl-C to stop)
$COMPOSE logs --since=30m api         # last 30 minutes
$COMPOSE logs --since=30m api | grep -iE 'error|exception|traceback'
```

Root stack service names are `app` and `db` instead of `api`:

```bash
docker compose logs --tail=200 app
docker compose logs --tail=200 db
```

Durable operational history lives in the database, not the logs: workflow
runs and task runs (status, attempts, error), approvals, audit events and
the event outbox. A run's state is readable over the API with an auth token:

```bash
curl -sS -H "Authorization: Bearer $TOKEN" "$BASE/api/runs/<run_id>"
```

## When the queue backs up

Work is a database-backed queue: each workflow run creates task rows
(`queued` → `running` under a 60-second lease → `completed`, or
`waiting_approval`, `blocked`, `cancelled`, `dead_letter`). One in-process
worker thread claims tasks one at a time, so throughput is serial by design
in the pilot. A backlog therefore means one of: a slow/hung provider call,
repeated failures retrying, approvals nobody has decided, or the worker
thread being down with the process.

1. Confirm the process and database are healthy first:

   ```bash
   curl -sS "$BASE/api/health"
   curl -sS "$BASE/api/ready"
   curl -sS "$BASE/api/kpis"     # approvals_waiting, leads_today
   $COMPOSE ps
   ```

2. Look for errors and retries in the recent logs:

   ```bash
   $COMPOSE logs --since=30m api | grep -iE 'error|exception|traceback|timeout'
   ```

3. Inspect the queue directly. Pilot (SQLite in the volume):

   ```bash
   $COMPOSE exec api python - <<'PY'
   import sqlite3
   con = sqlite3.connect("/data/app.db")
   for row in con.execute(
       "SELECT status, step, COUNT(*) FROM task_runs GROUP BY status, step ORDER BY 1, 2"
   ):
       print(row)
   print("oldest queued:")
   for row in con.execute(
       SELECT id, run_id, step, attempts, lease_until FROM task_runs "
       "WHERE status='queued' ORDER BY id LIMIT 10"
   ):
       print(row)
   print("dead letters:")
   for row in con.execute(
       "SELECT id, run_id, step, attempts, substr(error,1,200) FROM task_runs "
       "WHERE status='dead_letter' ORDER BY id DESC LIMIT 10"
   ):
       print(row)
   PY
   ```

   If the SQLite filename differs, find it first:
   `$COMPOSE exec api sh -c 'ls -la /data'`. For the root stack use
   `docker compose exec db psql -U agentos -d agentos -c "SELECT status, step, COUNT(*) FROM task_runs GROUP BY status, step ORDER BY 1, 2;"`
   and the same queries with `LIMIT` syntax unchanged.

4. Act on what you find:

   - Many `waiting_approval` / high `approvals_waiting`: this is a human
     bottleneck, not an outage. Get the approvals decided in the dashboard;
     do not approve on a customer's behalf to drain the queue.
   - Tasks stuck `running` with an old lease: the worker re-claims a task
     automatically once its 60-second lease expires, so a single stuck task
     self-heals within about a minute of the process being healthy. If the
     same task keeps cycling, read its `error` column and the logs — it is
     failing, not stuck.
   - Growing `dead_letter`: tasks failed 3 attempts and stopped. Read the
     stored `error` values; fix the cause (provider key, connector config,
     bad input) before re-queueing anything. Never bulk-reset dead letters
     without knowing why they died — a `send` step may have partially
     delivered.
   - Everything queued, nothing running, health OK: restart only this
     stack's app container to restart the worker thread:

     ```bash
     $COMPOSE restart api
     curl -sS "$BASE/api/health"
     curl -sS "$BASE/api/kpis"
     ```

     Queued work survives the restart because it lives in the database;
     idempotency keys prevent duplicate runs on re-enqueue.

5. After any intervention, watch the queue drain:

   ```bash
   watch -n 10 "curl -sS $BASE/api/kpis"
   ```

## Rotating a key without downtime

Applies to provider/connector keys (`GEMINI_API_KEY`, `JEV_API_KEY`,
`OPENAI_API_KEY`, LiveKit and connector credentials) and to `JWT_SECRET`
with the caveat below. The app reads environment variables at process
start, so rotation is: create the new key, deploy it, verify, then revoke
the old one. The overlap window is what makes it zero-downtime — never
revoke first.

```bash
# 1. In the provider console, create the NEW key. Keep the old one active.
# 2. Update the value in the server's .env (names are listed in README.md).
#    Edit on the server only; never paste the value into chat, git or logs.
# 3. Recreate only the app container so it picks up the new environment:
$COMPOSE up -d --force-recreate api
# 4. Verify health, readiness and a real provider-backed action:
curl -sS "$BASE/api/health"
curl -sS "$BASE/api/ready"
curl -sS "$BASE/api/kpis"
$COMPOSE logs --since=5m api | grep -iE 'error|exception|401|403'
# 5. Only after a provider-backed step succeeds, revoke the OLD key
#    in the provider console.
# 6. Re-check logs after revocation to catch anything still using it:
$COMPOSE logs --since=5m api | grep -iE 'error|exception|401|403'
```

Caveats:

- `--force-recreate` restarts the app container, so in-flight HTTP requests
  drop and the worker pauses for a few seconds; queued tasks are safe in
  the database and resume automatically. Schedule it in a quiet minute if
  that matters, but no data or queue state is lost.
- `JWT_SECRET` rotation invalidates every outstanding auth token: users are
  logged out and must sign in again. There is no dual-secret verification,
  so treat this one as a planned, communicated event rather than a silent
  rotation.
- Database credentials (`DATABASE_URL` / the root stack's Postgres
  password) must be rotated in the database and in `.env` together, in
  that order, or readiness will fail until both match.
- If verification in step 4 fails, put the old value back in `.env` and
  repeat step 3 — the old key is still valid because you have not revoked
  it yet.

## Services

- **App** (`api` in the pilot stack, `app` in the root stack): FastAPI +
  dashboard + in-process task worker thread. Loopback only
  (`127.0.0.1:8090` pilot, `127.0.0.1:8080` root) behind the host
  reverse proxy.
- **Database**: SQLite file on the `appdata` volume (pilot) or
  PostgreSQL 16 (`db` service, `pgdata` volume; `deploy/postgres.compose.yml`
  stands the database up on its own).
- **Scheduler**: not a service and not started by the app — see
  "Automation scheduler" below.
- **Voice worker** (optional, separate deploy): LiveKit agent process;
  the API boots and serves without it.

## Environment variables

Names only; values live in the server `.env`, never in git or chat.
Per-tenant overrides use the `<NAME>_TENANT_<tenant_id>` suffix where a
connector supports them (Google refresh token, outreach credentials,
owner-report settings).

Required in production:

| Name | Purpose |
| --- | --- |
| `DATABASE_URL` | SQLAlchemy URL; SQLite file (pilot) or PostgreSQL |
| `JWT_SECRET` | Auth token signing; must be set outside local dev |
| `ENVIRONMENT` | Environment name reported by health endpoints |

Core / demo (optional, sensible defaults):

| Name | Purpose |
| --- | --- |
| `DEMO_MODE`, `DEMO_TENANT_SLUG` | Explicit demo tenant on/off and its slug |
| `ENABLED_PACKS` | Comma-separated industry pack keys to enable |
| `DEFAULT_PACK` | Pack used when none is selected |
| `TOKEN_TTL_SECONDS` | Auth token lifetime |
| `RATE_LIMIT_ENABLED`, `RATE_LIMIT_TOKEN_PER_WINDOW`, `RATE_LIMIT_TENANT_PER_WINDOW`, `RATE_LIMIT_WINDOW_SECONDS` | Per-token/per-tenant API rate limits (database-backed, shared across instances; fail open on store error) |
| `SECURITY_CSP`, `SECURITY_HSTS` | Security-header overrides |

Providers and connectors (only for features you enable; missing
credentials mean honest `not_connected`/`dry_run`, never fake success):

| Name | Purpose |
| --- | --- |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Model provider |
| `OPENAI_API_KEY` | Optional alternate provider |
| `JEV_API_KEY`, `JEV_API_URL`, `JEV_MODEL` | Optional decision provider; rules fallback without it |
| `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REDIRECT_URI` | Google Calendar/Gmail OAuth app (aliases `GMAIL_CLIENT_ID`/`GMAIL_CLIENT_SECRET`) |
| `GOOGLE_OAUTH_STATE_SECRET`, `GOOGLE_CALENDAR_ID` | OAuth state signing; target calendar (default `primary`) |
| `GOOGLE_REFRESH_TOKEN_TENANT_<id>` | Per-tenant Google refresh token; no shared fallback |
| `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_TENANT_SLUG` | WhatsApp Cloud API + webhook tenant |
| `WABRIDGE_APP_KEY`, `WABRIDGE_AUTH_KEY`, `WABRIDGE_DEVICE_ID`, `WABRIDGE_TEMPLATE_ID` | Wabridge WhatsApp sending |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot API outreach |
| `OUTREACH_CHANNEL` (+ `_TENANT_<id>`) | Default outreach channel per tenant |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Email sending |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | LiveKit voice transport |
| `VOICE_API_BASE`, `VOICE_BROKER_NAME` | Voice agent wiring |
| `OWNER_REPORT_RECIPIENT`, `OWNER_REPORT_CHANNEL`, `OWNER_REPORT_TZ` (+ `_TENANT_<id>`) | Daily owner report target; default 20:00 Asia/Kolkata |

Other connector keys (CRM, telephony, search, ads) follow the same
pattern; check the connector you are enabling under `app/connectors/`
for its exact names before deploying it.

## Health endpoints (verify after every deploy)

```bash
curl -sS "$BASE/healthz"     # liveness, no DB: expect 200
curl -sS "$BASE/readyz"      # readiness, DB check: 200 ready / 503 not
curl -sS "$BASE/api/health"  # version + environment
curl -sS "$BASE/api/ready"
curl -sS "$BASE/api/kpis"
```

`/healthz` green but `/readyz` red means the process is up and the
database is not reachable — fix the database before restarting the app.

## Database migrations (explicit step)

The migration runner is **not** run at container start. After deploying
a build that changes schema or RLS, run it once, deliberately:

```bash
$COMPOSE exec api python -m app.migrations.runner --status   # check only
$COMPOSE exec api python -m app.migrations.runner --dry-run  # planned DDL
$COMPOSE exec api python -m app.migrations.runner            # apply
```

For PostgreSQL, apply as the owner role; the app itself must connect
as a `NOSUPERUSER NOBYPASSRLS` role or row-level security is bypassed.
On SQLite the runner is a no-op success. `--rollback` drops the RLS
policies and disables RLS — only as a deliberate, reviewed action.
See `docs/POSTGRES_MIGRATION.md`.

## Automation scheduler

Follow-ups, missed-call rescue, no-show reminders, the daily owner
report and CRM duplicate checks run from one tick entrypoint. It does
not start itself; schedule it. One tick processes everything due:

```bash
$COMPOSE exec api python -m app.scheduler                 # all tenants
$COMPOSE exec api python -m app.scheduler --tenant-id 1   # one tenant
```

Cron on the host (every 5 minutes is a sane pilot cadence; ticks are
idempotent, so overlap is safe but wasteful):

```cron
*/5 * * * * cd /path/to/agent-os && docker compose -f deploy/demo.compose.yml exec -T api python -m app.scheduler >> /var/log/agent-os-scheduler.log 2>&1
```

Or a systemd timer running the same command. Without a schedule,
follow-ups and the 20:00 owner report simply do not happen — check the
log after installing it, and confirm a tick prints its JSON summary.

## Backup and restore

Back up before every deploy that touches schema, and on a schedule.
Never use `docker compose down -v` — it deletes the data volume.

Pilot (SQLite on the `appdata` volume) — consistent online backup:

```bash
$COMPOSE exec api python - <<'PY'
import sqlite3
src = sqlite3.connect("/data/app.db")
dst = sqlite3.connect("/data/backup.db")
src.backup(dst)
dst.close(); src.close()
print("backup written")
PY
docker cp "$($COMPOSE ps -q api):/data/backup.db" ./agent-os-backup-$(date +%F).db
```

Restore (pilot): stop only this stack, put the file back, start, verify.

```bash
$COMPOSE down
docker run --rm -v agent-os_appdata:/data -v "$PWD":/host alpine \
  cp /host/agent-os-backup-YYYY-MM-DD.db /data/app.db
$COMPOSE up -d --build
curl -sS "$BASE/healthz" && curl -sS "$BASE/readyz" && curl -sS "$BASE/api/kpis"
```

(Volume name prefix depends on the compose project name; confirm with
`docker volume ls` before the restore copy.)

PostgreSQL (root stack or `deploy/postgres.compose.yml`):

```bash
docker compose exec db pg_dump -U agentos -d agentos -Fc > agent-os-$(date +%F).dump
# restore into an empty database:
docker compose exec -T db pg_restore -U agentos -d agentos --clean --if-exists < agent-os-YYYY-MM-DD.dump
python -m app.migrations.runner --status   # then apply if needed, owner role
curl -sS "$BASE/healthz" && curl -sS "$BASE/readyz"
```

Keep at least one backup copy off the host. A backup that has never
been restored is a hope, not a backup — test the restore on a scratch
volume/database before you need it.

## Release verification record

Base `b8c3be71` (29 Dec 2026): `pytest -q` 790 passed, 1 skipped;
`ruff check app tests` clean. Known limitations that affect operations
(shared connector credentials, untested
Google consent, scheduler not auto-started) are listed in
`docs/RELEASE_NOTES.md` — read them before a production promise.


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
