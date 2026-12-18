# SQLite → Postgres migration

Agent OS runs on SQLite by default and needs no code change to run on
Postgres: the same SQLAlchemy models, tenant guard and boot migrations work
on both. This note is the runbook for when a deployment outgrows SQLite
(multiple app instances, heavier write load, managed backups).

Nothing in this process deletes data. The SQLite file stays untouched until
the Postgres copy is verified, and rollback is just pointing
`DATABASE_URL` back at it.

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

## Steps

1. **Install the driver** (only needed for Postgres, deliberately not a
   hard dependency):

   ```bash
   pip install "psycopg[binary]"
   ```

2. **Create the database** and note its URL, e.g.
   `postgresql://user:password@host:5432/agentos`. Keep the password in the
   environment / secret store, never in the repo or chat.

3. **Create the schema** by booting the app once against the empty
   database, or directly:

   ```bash
   DATABASE_URL=postgresql://... python -c "from app.db import init_db; init_db()"
   ```

4. **Copy the data.** Stop writes first (maintenance window), keep the
   SQLite file as the untouched fallback, then copy table by table.
   `pgloader` handles this in one command:

   ```bash
   pgloader sqlite:///path/to/agentos.db postgresql://user:password@host/agentos
   ```

   Without pgloader, dump each table to CSV from SQLite and `\copy` it into
   Postgres in foreign-key order (tenants/users first, then memberships,
   agents, leads, workflow_runs, task_runs, approvals, audit_events,
   event_outbox, and the rest).

5. **Reset sequences.** After copying rows with explicit ids, advance each
   Postgres sequence past the max id, or the first insert will collide:

   ```sql
   SELECT setval(pg_get_serial_sequence('tenants', 'id'),
                 (SELECT COALESCE(MAX(id), 1) FROM tenants));
   -- repeat per table, or script it from information_schema
   ```

6. **Verify before switching traffic:** row counts per table match the
   SQLite source, login works, the demo page loads, one lead intake and one
   run complete, and the daily digest numbers match the old database.

7. **Switch** by setting `DATABASE_URL` to the Postgres URL and restarting.
   Keep the SQLite file read-only as the rollback copy until the new
   database has run cleanly for an agreed period; only then archive it.
   Rollback at any point before new writes land = restore the old
   `DATABASE_URL` and restart.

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
