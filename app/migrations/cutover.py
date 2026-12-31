"""SQLite -> Postgres data cutover with verification (Batch 2, M1).

The schema/RLS half of the move already exists (``app.migrations.runner``);
this module is the *data* half that docs/POSTGRES_MIGRATION.md used to
delegate to pgloader / manual CSV copies. It copies every table in
``Base.metadata`` (foreign-key order) from a SQLite source into a Postgres
destination, then proves the copy landed intact before committing:

* per-table row counts and SHA-256 checksums over a canonical encoding of
  every row (ordered by primary key) must match source vs destination,
  checked **inside the destination transaction** -- a mismatch rolls the
  whole copy back, so the destination is never left half-copied;
* the destination must start empty (any non-empty target table aborts
  before a single row is written; use a fresh database, or empty it
  deliberately yourself -- this tool never deletes);
* unknown source tables/columns (data this codebase does not know about)
  abort the copy unless explicitly allowed, so nothing is silently lost;
* a source table/column missing because the SQLite file predates it is
  treated as empty / default-filled and reported, not an error;
* on Postgres the copy runs with the RLS system context
  (``app.system=1``, transaction-local) so FORCE row-level security does
  not block the owner copy, and identity sequences are advanced past the
  copied ids in the same transaction;
* SQLite type drift is coerced to the destination column type (ISO text
  -> aware datetime, 0/1 -> bool), and checksums normalise the same way,
  so a faithful copy verifies equal across the two backends.

Modes (CLI defaults to dry-run; nothing is written without ``--execute``):

    # Plan + source counts/checksums only, writes nothing:
    python -m app.migrations.cutover --source-url sqlite:////data/app.db \
        --dest-url postgresql://<owner>:...@host/agentos
    # Copy (schema must already exist; see --create-schema), verify, commit:
    python -m app.migrations.cutover --source-url ... --dest-url ... --execute
    # Re-check an already-copied destination against the source:
    python -m app.migrations.cutover --source-url ... --dest-url ... --verify-only

``--source-url`` defaults to ``$CUTOVER_SOURCE_URL``, ``--dest-url`` to
``$DATABASE_URL``. Run the copy as the table owner (sequence reset needs
it); switch the app to the least-privilege role afterwards. Stop writes
to the SQLite source first (maintenance window): the source is read in
one transaction, but a live writer can still commit between tables on
some journal modes. Full procedure: docs/POSTGRES_CUTOVER_RUNBOOK.md.

Exit codes: 0 = dry-run plan ok / copy verified / verify match,
1 = refusal, mismatch or database error, 2 = bad flags. Logs name tables
and counts only -- never a URL or password (errors are redacted).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Callable, Dict, List, Optional, Sequence

from sqlalchemy import Boolean, Date, DateTime, Float, Integer, LargeBinary
from sqlalchemy import Numeric, inspect, select, text
from sqlalchemy.engine import Connection, Engine

from ..db import RLS_SYSTEM_SETTING, RLS_TENANT_SETTING, Base, make_engine
from .runner import redact

BATCH_SIZE = 500
# SQLite bookkeeping, never application data.
_IGNORED_SOURCE_TABLES = frozenset({"sqlite_sequence", "sqlite_stat1"})


class CutoverError(RuntimeError):
    """Refusal or verification failure; nothing was committed."""


@dataclass
class TableReport:
    table: str
    source_rows: int = 0
    dest_rows: Optional[int] = None  # None: table absent in destination
    copied_rows: int = 0
    source_checksum: str = ""
    dest_checksum: Optional[str] = None
    match: Optional[bool] = None  # None: not compared (dry-run)
    source_missing: bool = False
    missing_source_columns: List[str] = field(default_factory=list)
    extra_source_columns: List[str] = field(default_factory=list)


@dataclass
class CutoverReport:
    mode: str  # "dry-run" | "copy" | "verify"
    tables: List[TableReport] = field(default_factory=list)
    unknown_source_tables: List[str] = field(default_factory=list)
    sequences_reset: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        if self.mode == "dry-run":
            return True
        return all(t.match for t in self.tables)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["ok"] = self.ok
        data["total_source_rows"] = sum(t.source_rows for t in self.tables)
        data["total_copied_rows"] = sum(t.copied_rows for t in self.tables)
        return data


def _register_all_models() -> None:
    from .postgres_rls import _register_all_models as register

    register()


def ordered_tables() -> list:
    """Every model table in foreign-key (parent-first) copy order."""
    _register_all_models()
    return list(Base.metadata.sorted_tables)


# --------------------------------------------------------------------------
# Canonical values: coercion for insert + checksum normalisation share the
# same rules so SQLite text datetimes / 0-1 bools verify equal to the
# Postgres timestamptz / boolean they become.
# --------------------------------------------------------------------------

def _parse_datetime(value) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        text_value = str(value).strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text_value)
    if parsed.tzinfo is None:  # SQLite stored naive UTC (models use utcnow)
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def coerce_value(column, value):
    """Coerce a SQLite-read value to the destination column's Python type."""
    if value is None:
        return None
    col_type = column.type
    if isinstance(col_type, Boolean):
        return bool(value) if not isinstance(value, str) else value.lower() in (
            "1", "true", "t", "yes")
    if isinstance(col_type, DateTime):
        return _parse_datetime(value)
    if isinstance(col_type, Date) and not isinstance(value, date):
        return date.fromisoformat(str(value)[:10])
    if isinstance(col_type, Integer) and not isinstance(value, bool):
        return int(value)
    if isinstance(col_type, Float):
        return float(value)
    if isinstance(col_type, Numeric) and not isinstance(value, Decimal):
        return Decimal(str(value))
    if isinstance(col_type, LargeBinary) and isinstance(value, str):
        return value.encode()
    return value


def _canonical(column, value) -> list:
    """Type-tagged canonical form; tags prevent '1' == 1 == True collisions."""
    if value is None:
        return ["null", ""]
    coerced = coerce_value(column, value)
    if isinstance(coerced, bool):
        return ["bool", "1" if coerced else "0"]
    if isinstance(coerced, datetime):
        return ["datetime", coerced.astimezone(timezone.utc).isoformat()]
    if isinstance(coerced, date):
        return ["date", coerced.isoformat()]
    if isinstance(coerced, (bytes, bytearray, memoryview)):
        return ["bytes", bytes(coerced).hex()]
    if isinstance(coerced, float):
        return ["float", repr(coerced)]
    if isinstance(coerced, Decimal):
        return ["decimal", format(coerced.normalize(), "f")]
    if isinstance(coerced, int):
        return ["int", str(coerced)]
    return ["str", str(coerced)]


def _order_columns(table, columns):
    pk = [c for c in table.primary_key.columns if c.name in columns]
    return pk if pk else list(columns)


def table_checksum(conn: Connection, table, column_names: Sequence[str]):
    """(row_count, sha256) over canonical rows ordered by primary key."""
    columns = [table.c[name] for name in column_names]
    stmt = select(*columns).order_by(*_order_columns(table, column_names))
    digest = hashlib.sha256()
    digest.update(json.dumps(list(column_names)).encode())
    count = 0
    for row in conn.execute(stmt):
        canonical = [_canonical(col, val) for col, val in zip(columns, row)]
        digest.update(json.dumps(canonical, separators=(",", ":")).encode())
        digest.update(b"\n")
        count += 1
    return count, digest.hexdigest()


# --------------------------------------------------------------------------
# Planning / verification shared by all modes
# --------------------------------------------------------------------------

def _source_columns(conn: Connection, table) -> Optional[List[str]]:
    inspector = inspect(conn)
    if table.name not in inspector.get_table_names():
        return None
    return [c["name"] for c in inspector.get_columns(table.name)]


def _set_system_context(conn: Connection) -> None:
    """RLS system context (transaction-local) so owner reads/copies are not
    denied by FORCE row-level security. No-op off Postgres."""
    if conn.dialect.name == "postgresql":
        conn.execute(text(
            "SELECT set_config(:tenant_setting, '', true), "
            "set_config(:system_setting, '1', true)"),
            {"tenant_setting": RLS_TENANT_SETTING,
             "system_setting": RLS_SYSTEM_SETTING})


def _plan(source: Engine, dest: Engine, mode: str) -> CutoverReport:
    """Source counts/checksums + destination state; writes nothing."""
    report = CutoverReport(mode=mode)
    tables = ordered_tables()
    known = {t.name for t in tables}
    with source.connect() as sconn, dest.connect() as dconn:
        _set_system_context(dconn)
        present_source = set(inspect(sconn).get_table_names())
        report.unknown_source_tables = sorted(
            present_source - known - _IGNORED_SOURCE_TABLES)
        present_dest = set(inspect(dconn).get_table_names())
        for table in tables:
            entry = TableReport(table=table.name)
            source_cols = _source_columns(sconn, table)
            if source_cols is None:
                entry.source_missing = True
                common: List[str] = []
            else:
                common = [c.name for c in table.columns if c.name in source_cols]
                entry.missing_source_columns = [
                    c.name for c in table.columns if c.name not in source_cols]
                entry.extra_source_columns = [
                    name for name in source_cols if name not in table.c]
            if common:
                entry.source_rows, entry.source_checksum = table_checksum(
                    sconn, table, common)
            else:
                entry.source_rows, entry.source_checksum = 0, hashlib.sha256(
                    json.dumps([]).encode()).hexdigest()
            if table.name in present_dest:
                if common:
                    entry.dest_rows, entry.dest_checksum = table_checksum(
                        dconn, table, common)
                else:
                    entry.dest_rows = dconn.execute(
                        select(text("count(*)")).select_from(table)).scalar() or 0
                    entry.dest_checksum = entry.source_checksum
                if mode == "verify":
                    entry.match = (
                        entry.dest_rows == entry.source_rows
                        and entry.dest_checksum == entry.source_checksum)
            report.tables.append(entry)
    return report


def _refuse_unknown(report: CutoverReport, allow_unknown: bool) -> None:
    extra_columns = {t.table: t.extra_source_columns for t in report.tables
                     if t.extra_source_columns}
    if allow_unknown:
        return
    if report.unknown_source_tables:
        raise CutoverError(
            "source has table(s) this codebase does not know: %s -- refusing "
            "to silently drop their data (pass --allow-unknown to override)"
            % ", ".join(report.unknown_source_tables))
    if extra_columns:
        detail = "; ".join("%s.%s" % (t, ",".join(cols))
                           for t, cols in sorted(extra_columns.items()))
        raise CutoverError(
            "source has column(s) the models do not know: %s -- refusing to "
            "silently drop their data (pass --allow-unknown to override)"
            % detail)


def dry_run(source: Engine, dest: Engine) -> CutoverReport:
    """Plan only: source counts/checksums and destination state, no writes."""
    return _plan(source, dest, mode="dry-run")


def verify(source: Engine, dest: Engine) -> CutoverReport:
    """Compare an already-copied destination against the source."""
    return _plan(source, dest, mode="verify")


def _reset_sequences(conn: Connection, tables) -> List[str]:
    """Advance Postgres identity sequences past copied ids (same txn)."""
    if conn.dialect.name != "postgresql":
        return []
    reset = []
    for table in tables:
        pk = list(table.primary_key.columns)
        if len(pk) != 1 or not isinstance(pk[0].type, Integer):
            continue
        # Table/column names come from our own metadata, never user input;
        # pg_get_serial_sequence returns NULL for non-serial columns and
        # setval(NULL, ...) is a no-op returning NULL.
        conn.execute(text(
            'SELECT setval(pg_get_serial_sequence(:table, :column), '
            'COALESCE((SELECT MAX("%s") FROM "%s"), 1), '
            'EXISTS (SELECT 1 FROM "%s"))'
            % (pk[0].name, table.name, table.name)),
            {"table": table.name, "column": pk[0].name})
        reset.append(table.name)
    return reset


def copy(source: Engine, dest: Engine, create_schema: bool = False,
         apply_rls: bool = False, allow_unknown: bool = False) -> CutoverReport:
    """Copy all tables in one destination transaction; verify before commit.

    Raises CutoverError (destination untouched / rolled back) when the
    destination is missing tables, is not empty, holds unknown-source
    data would be dropped, or post-copy counts/checksums differ.
    """
    if create_schema:
        _register_all_models()
        Base.metadata.create_all(bind=dest)
    plan = _plan(source, dest, mode="copy")
    _refuse_unknown(plan, allow_unknown)
    missing_dest = [t.table for t in plan.tables if t.dest_rows is None]
    if missing_dest:
        raise CutoverError(
            "destination is missing table(s): %s -- run "
            "`python -m app.migrations.runner` as the owner first "
            "(or pass --create-schema)" % ", ".join(missing_dest))
    non_empty = ["%s (%d rows)" % (t.table, t.dest_rows)
                 for t in plan.tables if t.dest_rows]
    if non_empty:
        raise CutoverError(
            "destination is not empty: %s -- cutover target must be a fresh "
            "database; this tool never deletes or merges" % ", ".join(non_empty))

    tables = {t.name: t for t in ordered_tables()}
    with source.connect() as sconn:
        # One read transaction for a consistent source view.
        sconn.execute(text("SELECT 1"))
        with dest.begin() as dconn:
            # Trusted system context for the owner copy (see
            # _set_system_context); transaction-local, cannot leak.
            _set_system_context(dconn)
            for entry in plan.tables:
                if entry.source_missing or entry.source_rows == 0:
                    continue
                table = tables[entry.table]
                source_cols = _source_columns(sconn, table) or []
                common = [c for c in table.columns if c.name in source_cols]
                rows = sconn.execute(
                    select(*common).order_by(
                        *_order_columns(table, [c.name for c in common])))
                batch: List[Dict] = []
                for row in rows:
                    batch.append({col.name: coerce_value(col, val)
                                  for col, val in zip(common, row)})
                    if len(batch) >= BATCH_SIZE:
                        dconn.execute(table.insert(), batch)
                        entry.copied_rows += len(batch)
                        batch = []
                if batch:
                    dconn.execute(table.insert(), batch)
                    entry.copied_rows += len(batch)
            plan.sequences_reset = _reset_sequences(
                dconn, [tables[t.table] for t in plan.tables])
            # Verify inside the transaction: mismatch => rollback, the
            # destination stays exactly as empty as we found it.
            for entry in plan.tables:
                table = tables[entry.table]
                source_cols = _source_columns(sconn, table)
                common = ([c.name for c in table.columns
                           if c.name in source_cols] if source_cols else [])
                if common:
                    entry.dest_rows, entry.dest_checksum = table_checksum(
                        dconn, table, common)
                else:
                    entry.dest_rows, entry.dest_checksum = 0, entry.source_checksum
                entry.match = (
                    entry.dest_rows == entry.source_rows
                    and entry.dest_checksum == entry.source_checksum
                    and entry.copied_rows == entry.source_rows)
            mismatched = [t.table for t in plan.tables if not t.match]
            if mismatched:
                raise CutoverError(
                    "post-copy verification failed for: %s -- transaction "
                    "rolled back, destination unchanged"
                    % ", ".join(mismatched))
    if apply_rls:
        from .postgres_rls import apply as apply_rls_policies

        apply_rls_policies(dest)  # no-op on SQLite
    return plan


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def _print_report(report: CutoverReport, out: Callable[[str], None]) -> None:
    for entry in report.tables:
        dest = "absent" if entry.dest_rows is None else str(entry.dest_rows)
        line = "%s: source=%d dest=%s" % (entry.table, entry.source_rows, dest)
        if report.mode == "copy":
            line += " copied=%d" % entry.copied_rows
        line += " checksum=%s" % entry.source_checksum[:12]
        if entry.match is not None:
            line += " match=%s" % entry.match
        if entry.source_missing:
            line += " (missing in source: treated as empty)"
        if entry.missing_source_columns:
            line += " (source lacks column(s) %s: defaults used)" % ",".join(
                entry.missing_source_columns)
        out(line)
    if report.unknown_source_tables:
        out("unknown source table(s), NOT copied: %s"
            % ", ".join(report.unknown_source_tables))
    if report.sequences_reset:
        out("sequences reset: %s" % ", ".join(report.sequences_reset))
    out("cutover %s: %s (%d source row(s) across %d table(s))"
        % (report.mode, "OK" if report.ok else "MISMATCH",
           sum(t.source_rows for t in report.tables), len(report.tables)))


def main(argv: Optional[Sequence[str]] = None,
         out: Callable[[str], None] = print,
         err: Optional[Callable[[str], None]] = None) -> int:
    if err is None:
        err = lambda message: print(message, file=sys.stderr)  # noqa: E731
    parser = argparse.ArgumentParser(
        prog="python -m app.migrations.cutover",
        description="Copy SQLite -> Postgres with row-count/checksum "
                    "verification. Default is a dry-run plan; --execute "
                    "performs the copy into an empty destination.")
    parser.add_argument("--source-url",
                        default=os.environ.get("CUTOVER_SOURCE_URL", ""),
                        help="SQLite source URL (default $CUTOVER_SOURCE_URL)")
    parser.add_argument("--dest-url",
                        default=os.environ.get("DATABASE_URL", ""),
                        help="Postgres destination URL, owner role "
                             "(default $DATABASE_URL)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--execute", action="store_true",
                       help="perform the copy (default: dry-run, no writes)")
    group.add_argument("--verify-only", action="store_true",
                       help="compare destination against source, no writes")
    parser.add_argument("--create-schema", action="store_true",
                        help="create missing destination tables first")
    parser.add_argument("--apply-rls", action="store_true",
                        help="apply RLS policies after a verified copy")
    parser.add_argument("--allow-unknown", action="store_true",
                        help="copy even if the source has unknown "
                             "tables/columns (their data is dropped)")
    parser.add_argument("--allow-sqlite-destination", action="store_true",
                        help="rehearsal only: allow a SQLite destination")
    parser.add_argument("--json", action="store_true",
                        help="print the report as JSON")
    args = parser.parse_args(argv)

    if not args.source_url or not args.dest_url:
        err("cutover: --source-url (or $CUTOVER_SOURCE_URL) and --dest-url "
            "(or $DATABASE_URL) are required")
        return 1
    try:
        source = make_engine(args.source_url)
        dest = make_engine(args.dest_url)
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        err("cutover: cannot build engines (%s): %s"
            % (type(exc).__name__, redact(str(exc), args.dest_url)))
        return 1
    if source.dialect.name != "sqlite":
        err("cutover: source must be SQLite (got %s)" % source.dialect.name)
        return 1
    if dest.dialect.name != "postgresql" and not args.allow_sqlite_destination:
        err("cutover: destination must be Postgres (got %s); "
            "--allow-sqlite-destination is for rehearsals only"
            % dest.dialect.name)
        return 1
    try:
        if args.verify_only:
            report = verify(source, dest)
        elif args.execute:
            report = copy(source, dest, create_schema=args.create_schema,
                          apply_rls=args.apply_rls,
                          allow_unknown=args.allow_unknown)
        else:
            report = dry_run(source, dest)
            if not args.allow_unknown:
                _refuse_unknown(report, allow_unknown=False)
    except CutoverError as exc:
        err("cutover: REFUSED: %s" % redact(str(exc), args.dest_url))
        return 1
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        err("cutover: FAILED (%s): %s"
            % (type(exc).__name__, redact(str(exc), args.dest_url)))
        return 1
    finally:
        source.dispose()
        dest.dispose()
    if args.json:
        out(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    else:
        _print_report(report, out)
        if not args.execute and not args.verify_only:
            out("dry-run: nothing written; re-run with --execute to copy")
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
