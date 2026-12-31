# Postgres cutover runbook — SQLite → Postgres, backup drill, rollback

Companion to `docs/POSTGRES_MIGRATION.md` (schema, RLS policies, roles).
This document is the operator procedure for the actual production move:
rehearse, freeze, copy with verification, switch, and — if needed — roll
back. Nothing here deletes the SQLite source; it stays the fallback until
the Postgres copy has run cleanly for an agreed period.

Tooling (Batch 2, M1):

| Piece | Command |
| --- | --- |
| Schema + RLS | `python -m app.migrations.runner [--status\|--dry-run\|--rollback]` |
| Data copy + verify | `python -m app.migrations.cutover [--execute\|--verify-only]` |
| Backup / restore drill | `python deploy/backup_restore_drill.py {backup\|restore\|drill} [--execute]` |

All three are dry-run / no-op safe by default where they write, never
print a DSN or password, and exit non-zero on any refusal or mismatch.
Gate every step below on exit code 0 — do not eyeball past a failure.

## Roles and credentials

- **Owner** (`agentos` in `deploy/postgres.compose.yml`, or the managed
  equivalent): migrations, cutover copy, backup/restore. Bypasses nothing
  once RLS is forced, but owns the tables, so it can run DDL and reset
  sequences.
- **App** (`agentos_app`, `NOSUPERUSER NOBYPASSRLS`, created per
  `docs/POSTGRES_MIGRATION.md`): the only role the running app uses.
  A superuser/`BYPASSRLS` app connection silently defeats RLS — never
  point `DATABASE_URL` at the owner in production.
- Passwords live in the secret store / environment only. The drill tool
  passes them via `PGPASSWORD`, never argv.

## Phase 0 — Rehearsal (days before, on a copy)

1. Take a consistent copy of the production SQLite file (online backup,
   see `docs/RUNBOOK.md`) and stand up a throwaway Postgres
   (`deploy/postgres.compose.yml` or managed scratch instance).
2. Run the whole sequence below against the copy, timing each phase.
   The rehearsal destination must be empty — the cutover tool refuses a
   non-empty target by design, rehearsals included.
3. Run the backup/restore drill against the rehearsal database
   (Phase 5) so the first restore you ever do is not during an incident.
4. Record: source row counts per table, copy duration, verification
   result, smoke results. These are the numbers the real window is
   judged against.

## Phase 1 — Preflight (before the window)

- [ ] Image contains the psycopg driver (`requirements.txt`:
      `psycopg[binary]>=3.2,<4`); app boots against a scratch Postgres.
- [ ] Destination Postgres provisioned, empty database created, owner
      and `agentos_app` roles created, grants + default privileges set.
- [ ] Schema + RLS applied as owner and verified:

  ```bash
  DATABASE_URL=postgresql://<owner>:...@host/agentos \
      python -m app.migrations.runner
  DATABASE_URL=postgresql://<owner>:...@host/agentos \
      python -m app.migrations.runner --status   # 20 tenant tables protected
  ```

- [ ] Dry-run the copy; review counts and any unknown-table refusal
      (unknown source tables/columns abort the real copy — resolve by
      modelling them or explicitly accepting the drop with
      `--allow-unknown`, never by ignoring the message):

  ```bash
  python -m app.migrations.cutover \
      --source-url sqlite:////data/app.db \
      --dest-url postgresql://<owner>:...@host/agentos
  ```

- [ ] SQLite backup taken and stored off-box; Postgres backup tooling
      (`pg_dump`/`pg_restore`/`psql` client versions ≥ server major)
      present where the drill will run.
- [ ] Maintenance window announced; rollback decision owner named;
      abort criteria agreed (below).

## Phase 2 — Freeze and copy (the window)

1. **Stop writes.** Stop the app/worker (or put it in maintenance mode)
   so the SQLite file is quiescent. The copy reads the source in one
   transaction, but a live writer is still a moving target.
2. **Snapshot the source.** Copy the SQLite file (plus `-wal`/`-shm` if
   present) to a timestamped, read-only location. This file is the
   rollback copy; the copy tool only reads it.
3. **Copy + verify** as the owner. One destination transaction: all 31
   tables in foreign-key order, RLS system context inside the
   transaction, sequences advanced past copied ids, then per-table row
   counts **and** SHA-256 checksums compared against the source before
   commit. Any mismatch rolls everything back — the destination stays
   empty and the source is untouched, so the fix is "diagnose, re-run",
   never "repair a half-copy".

   ```bash
   python -m app.migrations.cutover \
       --source-url sqlite:////data/app.db \
       --dest-url postgresql://<owner>:...@host/agentos \
       --execute --apply-rls
   ```

4. **Independent re-verify** (fresh connections, catches anything the
   in-transaction check could not):

   ```bash
   python -m app.migrations.cutover \
       --source-url sqlite:////data/app.db \
       --dest-url postgresql://<owner>:...@host/agentos --verify-only
   DATABASE_URL=postgresql://<owner>:...@host/agentos \
       python -m app.migrations.runner --status
   ```

## Phase 3 — Smoke test on Postgres (before traffic)

Start the app against Postgres as **`agentos_app`** (not the owner) on a
non-public port and check, in order:

- [ ] Boot succeeds (boot fails closed if RLS is missing — a clean boot
      as the app role is itself evidence the policies exist).
- [ ] Login works; demo/tenant pages load; counts match Phase 1 numbers.
- [ ] One lead intake end-to-end (stored, workflow run queued) and one
      worker run completes.
- [ ] Tenant isolation at the database layer: a bare `psql` session as
      `agentos_app` with no settings sees **0 rows** in `leads`; with
      `SET app.tenant_id = '<id>'; SET app.system = '0';` it sees only
      that tenant's rows.
- [ ] First insert into a copied table does not collide on id
      (sequence reset worked).

## Phase 4 — Switch

1. Set the production `DATABASE_URL` to the `agentos_app` Postgres URL.
2. Restart app + worker; watch logs, error rate, and one real lead/run.
3. Keep the SQLite snapshot read-only and untouched. Announce the
   point of no return (Phase 6) once real writes land on Postgres.

## Phase 5 — Backup / restore drill (recurring)

A backup that has never been restored is a hope, not a backup. Run the
drill after the cutover, then on a schedule (weekly is a sane start) and
after every Postgres major upgrade. The scratch database must exist and
be disposable; the tool refuses to restore over the source database.

```bash
# Dry-run first: prints pg_dump/pg_restore/psql commands, runs nothing.
python deploy/backup_restore_drill.py drill \
    --source-url postgresql://<owner>:...@host/agentos \
    --scratch-url postgresql://<owner>:...@host/agentos_drill \
    --backup-file /backups/agentos-$(date +%F).dump
# For real: backup (+ .sha256 sidecar), archive list, restore into
# scratch, verify queries (table count, tenants, leads).
python deploy/backup_restore_drill.py drill \
    --source-url postgresql://<owner>:...@host/agentos \
    --scratch-url postgresql://<owner>:...@host/agentos_drill \
    --backup-file /backups/agentos-$(date +%F).dump --execute
```

Record drill date, backup size, checksum prefix, restore duration and
verify-query results. A failed drill is an incident: fix backup tooling
before trusting the next backup. Production backups themselves should
also be scheduled independently of the drill (managed snapshots and/or
`backup` mode on a timer, copied off-box, retention agreed); the drill
proves they restore.

## Phase 6 — Rollback

Decide by **whether new writes have landed on Postgres**, not by how
bad the problem feels:

### A. Before the switch (Phases 2–3 fail)
Nothing to roll back. Source is untouched; destination is either empty
(copy rolled back) or a verified copy nobody is using. Fix the cause,
re-run. If the window expires, restart the app on SQLite and reschedule.

### B. After switch, before meaningful new writes
Point `DATABASE_URL` back at the SQLite snapshot and restart. Data loss
is limited to writes since the switch — enumerate them first (lead
intake since switch time) and replay manually if any matter.

### C. After real writes on Postgres (point of no return)
**Do not flip back to SQLite** — it is now stale and flipping silently
loses every write since the switch. Instead, in order of preference:

1. Fix forward on Postgres (the usual case: config, role grants,
   connection limits).
2. Restore the latest Postgres backup into a fresh database with the
   drill tool (`restore` mode; `--allow-same-database` only for a true
   disaster restore over the live name, with writes stopped), verify,
   repoint `DATABASE_URL`, restart. Writes after that backup are lost —
   state the window explicitly to stakeholders.
3. Reverse-copy to SQLite only as a last resort and only with a
   deliberate, reviewed export: there is intentionally no automated
   Postgres→SQLite tool, because an unreviewed one is how data gets
   silently mangled during an incident.

### RLS-only rollback
If policies themselves are the problem (app role locked out), as owner:

```bash
DATABASE_URL=postgresql://<owner>:...@host/agentos \
    python -m app.migrations.runner --rollback   # drops policies, data untouched
```

The ORM tenant guard still isolates tenants; re-apply with
`python -m app.migrations.runner` once fixed and re-run `--status`.
Treat any period without RLS as a security-relevant event and log it.

## Abort criteria (stop, stay on SQLite, reschedule)

- Dry-run or copy reports unknown source tables/columns nobody can explain.
- Counts/checksums mismatch after one diagnosed re-run.
- `--status` shows any tenant table unprotected.
- Smoke test fails on login, lead intake, or the bare-connection
  zero-rows check.
- Window remaining < rehearsal copy+verify+smoke time × 1.5.

## Known limits

- Copy is single-transaction and single-threaded (batched inserts):
  right for pilot-scale data and all-or-nothing safety; a multi-GB
  source would want a staged/`COPY`-based loader and a longer window.
- Checksums cover the columns the models know; `--allow-unknown` drops
  are reported, never checksummed.
- No automated Postgres→SQLite reverse copy (see Phase 6C).
- Live-Postgres behaviour is covered by opt-in tests
  (`TEST_POSTGRES_URL`); CI without Postgres proves the same code paths
  on SQLite→SQLite plus command construction for the drill.
