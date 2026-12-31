# SQLite → Postgres migration

Agent OS runs on SQLite by default and needs no code change to run on
Postgres: the same SQLAlchemy models, tenant guard and boot migrations work
on both. This note is the runbook for when a deployment outgrows SQLite
(multiple app instances, heavier write load, managed backups).

Nothing in this process deletes data. The SQLite file stays untouched until
the Postgres copy is verified, and rollback is just pointing
`DATABASE_URL` back at it. For the production procedure — rehearsal,
freeze, verified copy, smoke, switch, backup/restore drill and the
rollback decision tree — follow `docs/POSTGRES_CUTOVER_RUNBOOK.md`.

## What already works

- `DATABASE_URL` accepts `sqlite:///...`, `postgres://...` and
  `postgresql://...`. Bare Postgres URLs are normalised to the psycopg (v3)
  driver in `app/db.py` (`normalize_database_url` / `make_engine`), because
  SQLAlchemy would otherwise pick the legacy psycopg2 dialect.
- `init_db()` creates every table with `create_all` on either backend.
- The SQLite-only column migrations (`tenants.pack_key`, lead status) check
  the dialect first and are no-ops on Postgres, where `create_all` already
  creates the columns.
- All queries are tenant-scoped through the session guard in `app/db.py`;
  that logic is backend-independent.
- On Postgres, row-level security is the second layer (M-PROD-03): every
  tenant table carries a `tenant_isolation` policy, applied idempotently by
  `app/migrations/postgres_rls.py` / `init_db()`. See "Row-level security"
  below. SQLite is unchanged and remains the default.

## Registry audit + dry-run (2D)

Every tenant table must be both RLS-registered (`RLS_TENANT_TABLES`) and
model-registered (discoverable by the ORM guard via `Base.registry`,
import-order independent through `app.db.register_all_models()` — the one
canonical model-module list used by boot, the migration runner and the
cutover). Audit the current schema and print the planned DDL without
writing anything or needing a Postgres URL:

```bash
python -m app.migrations.postgres_rls --dry-run-audit   # exit 1 on any gap
```

Counts are computed from the live metadata, never hard-coded. The cutover
dry-run (`python -m app.migrations.cutover`, default mode) likewise writes
nothing; see `docs/POSTGRES_CUTOVER_RUNBOOK.md`. Decision-layer tables
(`decision_policies`, `decision_metrics`) are model-registered but keep
their predicate-required contract in the ORM guard.

## The psycopg driver ships in the image (M-PROD-04)

`DATABASE_URL=postgres://...` is normalised to `postgresql+psycopg://...`,
and `requirements.txt` now carries the driver:

```text
psycopg[binary]>=3.2,<4
```

The `[binary]` extra bundles libpq in a manylinux wheel, so the
`python:3.12-slim` (Debian/glibc) base needs no apt packages. The
`Dockerfile` copies `requirements.txt` and installs it before copying app
code (dependency layer stays cached across app-only changes) and runs
`python -c "import psycopg"` at build time, so a wheel/base mismatch fails
the build instead of the first Postgres boot. Rebuild the image to pick
the driver up; do not paper over a stale image with a compose `command:`
that pip-installs at boot.

## Deploy-time migration runner (M-PROD-04)

Run this **before** starting the app against Postgres, as the table owner
(or a superuser) — the least-privilege app role cannot run DDL, by design.
It is safe to re-run on every deploy:

```bash
# Create any missing tables, apply RLS idempotently, verify coverage:
DATABASE_URL=postgresql://<owner>:...@host/agentos \
    python -m app.migrations.runner
# Check only (no changes); exit 1 if any tenant table is missing/unprotected:
DATABASE_URL=postgresql://<owner>:...@host/agentos \
    python -m app.migrations.runner --status
# Print the planned DDL without changing anything:
DATABASE_URL=postgresql://<owner>:...@host/agentos \
    python -m app.migrations.runner --dry-run
# RLS only, when the schema is managed elsewhere:
DATABASE_URL=postgresql://<owner>:...@host/agentos \
    python -m app.migrations.runner --no-create-tables
# Rollback: drop policies, disable RLS (data untouched):
DATABASE_URL=postgresql://<owner>:...@host/agentos \
    python -m app.migrations.runner --rollback
```

`python -m app.migrations` is the same entry point. Exit codes: `0` =
done (SQLite `DATABASE_URL` is a no-op in every mode), `1` = incomplete
schema, unprotected table, missing driver, or database error, `2` = bad
flags. Logs name tables and counts only — never the DSN or password;
error text is redacted before printing.

Partial failure: table creation commits on its own; the RLS DDL then runs
as **one transaction** that rolls back whole, so a failed run can leave
tables created but policies not yet applied — never a half-policied
subset. Fix the cause (usually: not running as the owner) and re-run;
every statement converges (`create_all` skips existing tables, policies
are dropped-if-exists and recreated). Until policies are in place the app
fails closed at boot as the app role (see "Boot behaviour" below), so no
traffic is served without the database layer.

The runner is **not** wired into container start yet: the Dockerfile CMD
is unchanged, and auto-running it as an entrypoint/init step (owner
credentials kept separate from the app role's) is a follow-up ticket.
Until then it is this explicit deploy step. The lower-level
`python -m app.migrations.postgres_rls [--verify|--rollback]` CLI from
M-PROD-03 still works; the runner is the one to gate deploys on because
it also creates missing tables, verifies afterwards, and sets the exit
code accordingly.

## Row-level security (Postgres only)

Every table with a `tenant_id` (20 today: memberships, agents,
agent_permissions, workflow_runs, task_runs, approvals, audit_events,
event_outbox, usage_records, meetings, meeting_turns, decision_policies,
decision_metrics, brain_documents, tenant_budgets, lead_touches,
follow_up_tasks, leads, properties, site_visits — `RLS_TENANT_TABLES` in
`app/db.py`, test-proven against the model metadata) gets:

```sql
ALTER TABLE "<table>" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "<table>" FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON "<table>";
CREATE POLICY tenant_isolation ON "<table>"
  USING (current_setting('app.system', true) = '1'
         OR tenant_id = CASE
              WHEN current_setting('app.tenant_id', true) ~ '^[0-9]+$'
              THEN current_setting('app.tenant_id', true)::bigint END)
  WITH CHECK ( ... same predicate ... );
```

`app/db.py` maintains the two settings transaction-locally
(`set_config(..., true)`), so they never leak across pooled connections:

| Session state | `app.tenant_id` | `app.system` | Database sees |
| --- | --- | --- | --- |
| Bound (`bind_tenant`, normal request) | the tenant id | `0` | only that tenant's rows, raw SQL included |
| Guard on, nobody bound | empty | `0` | no tenant rows (deny) |
| Never bound (system session) | empty | `1` | all rows |
| Bare connection, no settings (psql, leaked DSN) | unset | unset | no tenant rows (deny, not an error) |

System sessions are the pre-existing trust boundary, unchanged from the ORM
guard: the worker claiming tasks across tenants, demo seeding,
registration, public lead intake (tenant resolved by slug, explicit
predicates), and identity resolution inside `resolve_tenant` before it
binds. Request handling must still bind first; RLS now makes a forgotten
predicate in a bound request harmless at the database layer too. Removing
the system flag entirely needs every one of those paths to bind explicitly
first — a later hardening ticket, not this one.

More semantics that matter:

- Missing/empty/garbage `app.tenant_id` denies. It never errors
  (`current_setting(..., true)` + regex before the cast) and never widens.
- A row with NULL `tenant_id` (columns are NOT NULL today) is denied in
  tenant mode and visible only to system sessions, for repair.
- `FORCE` subjects the table owner, but a **superuser or `BYPASSRLS` role
  bypasses RLS completely**. The app must connect as a plain role (below);
  the compose `POSTGRES_USER` is a superuser and is for migrations only.
- Tenant switching inside one transaction works: the context is re-synced
  from session state before ORM execution, so `resolve_tenant`'s
  membership read runs as system and the following bind flips the same
  transaction to the chosen tenant.
- Caveat: binding inside a SAVEPOINT and rolling back to that savepoint
  reverts the settings with it. Nothing in the codebase does this today.
- Assumes the default `public` schema.

### Roles

Run once as the owner/superuser, then point the app at the app role:

```sql
CREATE ROLE agentos_app LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD '<from secret store>';
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO agentos_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO agentos_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO agentos_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO agentos_app;
```

### Apply / verify / rollback RLS

Use the deploy runner above (`python -m app.migrations.runner`,
`--status`, `--dry-run`, `--rollback`) as the table owner. The
M-PROD-03 module CLI remains available for the same operations without
the runner's create-tables/verify/exit-code wrapping:

```bash
DATABASE_URL=postgresql://<owner>:...@host/agentos \
    python -m app.migrations.postgres_rls            # apply
DATABASE_URL=postgresql://<owner>:...@host/agentos \
    python -m app.migrations.postgres_rls --verify   # check only
DATABASE_URL=postgresql://<owner>:...@host/agentos \
    python -m app.migrations.postgres_rls --rollback # drop policies
```

Boot behaviour: `init_db()` on Postgres applies the policies idempotently
when connecting as owner/superuser. As the app role it cannot run DDL, so
it verifies instead and **fails closed at boot** if any existing tenant
table is unprotected. So the order is: run the migration runner as owner
first, then start the app as `agentos_app`.

### Smoke test (lead intake + one run)

Against a throwaway database, with an image rebuilt after M-PROD-04 (or
`pip install "psycopg[binary]>=3.2,<4"` locally):

```bash
POSTGRES_PASSWORD=... docker compose -f deploy/postgres.compose.yml up -d
DATABASE_URL=postgresql://<owner>:...@127.0.0.1:5432/agentos \
    python -m app.migrations.runner                  # create tables + RLS
DATABASE_URL=postgresql://<owner>:...@127.0.0.1:5432/agentos \
    python -m app.migrations.runner --status         # all enabled/forced/policy
DATABASE_URL=postgresql://agentos_app:...@127.0.0.1:5432/agentos \
    TEST_POSTGRES_URL=$DATABASE_URL \
    python -m pytest -q tests/test_rls_postgres.py   # live cross-tenant deny
# Boot the app on the app role, then one lead intake:
curl -s -X POST http://127.0.0.1:8080/api/leads -H 'Content-Type: application/json' \
  -d '{"tenant":"<demo-tenant-slug>","name":"Smoke","phone":"9000000001","source":"smoke"}'
# Expect: lead stored, one lead_response workflow run queued for that
# tenant, and a bare psql SELECT on leads (no settings) returns 0 rows.
```

## Steps

1. **Use an image with the driver** (M-PROD-04: `psycopg[binary]>=3.2,<4`
   is in `requirements.txt`; rebuild the image). Locally outside Docker:

   ```bash
   pip install "psycopg[binary]>=3.2,<4"
   ```

2. **Create the database** and note its URL, e.g.
   `postgresql://user:password@host:5432/agentos`. Keep the password in the
   environment / secret store, never in the repo or chat.

3. **Create the schema and RLS policies** as the table owner, then create
   the `agentos_app` role (see "Row-level security" above):

   ```bash
   DATABASE_URL=postgresql://<owner>:...@host/agentos \
       python -m app.migrations.runner
   DATABASE_URL=postgresql://<owner>:...@host/agentos \
       python -m app.migrations.runner --status
   ```

4. **Copy the data** with the cutover tool (Batch 2, M1). Stop writes
   first (maintenance window), keep the SQLite file as the untouched
   fallback, then dry-run and execute. The copy is one destination
   transaction over all model tables in foreign-key order, refuses a
   non-empty destination or unknown source tables/columns, resets
   identity sequences, and verifies per-table row counts **and**
   SHA-256 checksums against the source before committing — a mismatch
   rolls back whole. Full procedure: `docs/POSTGRES_CUTOVER_RUNBOOK.md`.

   ```bash
   python -m app.migrations.cutover \
       --source-url sqlite:////data/app.db \
       --dest-url postgresql://<owner>:...@host/agentos          # dry-run
   python -m app.migrations.cutover \
       --source-url sqlite:////data/app.db \
       --dest-url postgresql://<owner>:...@host/agentos \
       --execute --apply-rls
   python -m app.migrations.cutover \
       --source-url sqlite:////data/app.db \
       --dest-url postgresql://<owner>:...@host/agentos --verify-only
   ```

5. **Sequences** are reset by the cutover tool in the same transaction
   (each identity sequence advanced past the copied max id), so the
   first post-switch insert cannot collide. If data was copied by any
   other route, reset them manually per table before switching.

6. **Verify before switching traffic:** row counts per table match the
   SQLite source, `python -m app.migrations.runner --status` is clean, login works, the demo
   page loads, one lead intake and one run complete (smoke above), a bare
   connection with no settings sees zero tenant rows, and the daily digest
   numbers match the old database.

7. **Switch** by setting the app's `DATABASE_URL` to the `agentos_app`
   Postgres URL (never the owner/superuser) and restarting. Keep the SQLite
   file read-only as the rollback copy until the new database has run
   cleanly for an agreed period; only then archive it. Rollback at any
   point before new writes land = restore the old `DATABASE_URL` and
   restart. To roll back RLS only, run `python -m app.migrations.runner --rollback` as owner;
   data is untouched either way.

## pgvector (optional)

Only needed if/when embedding search is added; nothing today requires it.

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

On managed Postgres this needs a plan/role that allows extensions. Add the
`vector` column and an index (`ivfflat`/`hnsw`) in a dedicated migration at
that time — do not add it speculatively.

## Notes

- Connection pooling: `make_engine` sets `pool_pre_ping=True` so stale
  connections from a managed Postgres failover are recycled. Tune
  `pool_size`/`max_overflow` in `app/db.py` if instance count grows.
- Timestamps are stored timezone-aware in the models; Postgres
  `timestamptz` preserves that, SQLite stores the naive UTC value — the
  copy step handles the conversion, spot-check a few rows in step 6.
- JSON payloads are stored as text (`payload`, `meta`), so no `jsonb`
  conversion is required for the move; converting later is optional.
