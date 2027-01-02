# DATA PROTECTION (M7)

Security and data-protection operations: secrets vault integration,
plan-aware per-tenant rate limits, PII retention, backup/restore
drill. Code lives in `app/dataprotection/`; nothing here runs on a
schedule by itself — every destructive step is an explicit operator
action.

## 1. Secrets

One resolver (`app.dataprotection.secrets.SecretResolver`) over three
backends, tried in order, first hit wins:

| Backend | Config | Notes |
|---|---|---|
| `env` | `SECRETS_ENV_PREFIX` | Today's behaviour; default. |
| `file` | `SECRETS_FILE` | Directory of one-file-per-secret (Docker/K8s mounts) or one JSON object file. |
| `vault` | `VAULT_ADDR`, `VAULT_MOUNT` (default `secret`), `VAULT_PATH_PREFIX` (default `agentos/`), `VAULT_TOKEN` | HashiCorp Vault KV-v2 over HTTP. Token read from env by name at call time; never in a URL or log. |

```bash
SECRETS_BACKENDS=vault,env          # vault first, env fallback
VAULT_ADDR=https://vault.internal:8200
VAULT_TOKEN=...                     # inject via your secret store, not git
SECRETS_CACHE_TTL_SECONDS=60        # rotation pickup window
```

Values come back as `SecretValue` — `repr`/`str`/logging are redacted;
call `.reveal()` only at the point of use. Rotation: values are
cached for the TTL, then re-read, so a rotated secret is picked up
without a restart; `resolver.rotate(name)` forces an immediate
re-read. A missing secret raises `SecretNotFound` — there is no
hard-coded fallback anywhere. Existing env-based config
(`app/config.py`) is unchanged; migrate call sites to the resolver
incrementally.

## 2. Per-tenant rate limits (plan-aware)

Counting stays where it was: DB-backed fixed window
(`app.auth_store`, M-PROD-13) enforced by `HardeningMiddleware`
(429 + `Retry-After`, health probes exempt, fail-open on store
error). M7 adds plan awareness on top
(`app.dataprotection.ratelimit`):

- A tenant with **no plan assignment** keeps the flat
  `RATE_LIMIT_TENANT_PER_WINDOW` (default 10000/60s) — zero behaviour
  change for existing deployments.
- Assign a plan per tenant, either in DB (`tenant_plans` table via
  `set_tenant_plan(db, tenant_id, "pro")`, optional per-tenant
  `limit_per_window` override) or env (`TENANT_PLANS=12:free,13:pro`).
- Plan limits (per `RATE_LIMIT_WINDOW_SECONDS`, default 60s):
  `free` 600, `starter` 3000, `standard` 10000, `pro` 30000,
  `enterprise` 0 = unlimited. Override any plan with
  `RATE_LIMIT_PLAN_<PLAN>_PER_WINDOW`.
- Isolation is unchanged: the bucket is the tenant resolved from the
  authenticated user's memberships, so one tenant exhausting its
  plan cannot throttle another, and a forged `X-Tenant-Id` spends
  nobody else's budget. Plan lookups cache for 60s and fail open to
  the flat limit.

## 3. PII retention

`app.dataprotection.retention`. Per-category windows; anonymize
(scrub PII, keep the row) where history/FKs matter, delete for
leaf/log tables:

| Category | Action | Default | Override |
|---|---|---|---|
| `leads` | anonymize name/phone/message | 730d | `RETENTION_LEADS_DAYS` |
| `meeting_turns` | anonymize speaker/text | 365d | `RETENTION_MEETING_TURNS_DAYS` |
| `event_outbox` | delete | 90d | `RETENTION_EVENT_OUTBOX_DAYS` |
| `usage_records` | delete | 730d | `RETENTION_USAGE_RECORDS_DAYS` |
| `audit_events` | delete | 2555d (7y) | `RETENTION_AUDIT_EVENTS_DAYS` |

A value of `0` disables a category (keep forever).

Safety contract: **dry-run is the default**, purge is
**tenant-scoped** (no all-tenants path), executed purges are
**audit-logged** (`retention.purge` AuditEvent per category, counts
only), and each run is **batch-bounded** (default 1000 rows/category).

```bash
# Dry-run report (all tenants, read-only; or one tenant):
python -m app.dataprotection.retention
python -m app.dataprotection.retention --tenant-id 12

# Actual purge for ONE tenant — explicit flag, repeat until
# remaining_expired reaches 0 if the backlog exceeds the batch:
python -m app.dataprotection.retention --tenant-id 12 --execute
```

There is deliberately no scheduler hook yet. When wiring one, run
the dry-run report first, review counts with the tenant owner, and
only then enable `--execute` per tenant.

## 4. Backup and restore drill

`app.dataprotection.backup`. SQLite gets a consistent online copy
(sqlite3 backup API) + JSON manifest (SHA-256, size, per-table row
counts); Postgres uses `pg_dump -Fc` / `pg_restore` with the password
in `PGPASSWORD` for the child process only — never in argv, logs or
the manifest (DSN redacted).

```bash
python -m app.dataprotection.backup backup --dest-dir /backups
python -m app.dataprotection.backup verify  /backups/agentos-<stamp>.db
python -m app.dataprotection.backup drill   /backups/agentos-<stamp>.db
# Restore is dry-run by default; --execute needs the app stopped first:
python -m app.dataprotection.backup restore /backups/agentos-<stamp>.db \
    --target /data/app.db            # prints the plan, writes nothing
python -m app.dataprotection.backup restore /backups/agentos-<stamp>.db \
    --target /data/app.db --execute --force
```

- **Drill** restores into a temporary location and verifies checksum
  + integrity + table counts there; the live database is never
  touched. For Postgres the drill proves the archive is readable
  (`pg_restore --list`); a full scratch-database restore remains a
  periodic operator step (RUNBOOK "Backup and restore").
- **Restore** refuses unverified backups and refuses to overwrite an
  existing SQLite target without `--force`.
- **Encryption at rest** is not reinvented in app code: put backups
  on an encrypted volume or object storage with server-side
  encryption, keep at least one copy off the host, and drill monthly.
  A backup that has never been restored is a hope, not a backup.
