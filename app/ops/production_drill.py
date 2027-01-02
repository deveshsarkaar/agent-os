"""Production drill: local/test DB backup + restore + migration dry-run.

One rehearsed, automated pass an operator can run before a deploy or a
cutover, against a *local or test* SQLite database only:

1. **Backup** -- SQLite online-backup API (consistent even while the
   source is open) into an explicit destination file, plus a
   ``.sha256`` sidecar and a row-count manifest.
2. **Restore** -- verify the sidecar, restore into a *new scratch
   file* (never over an existing file, never over the source), then
   prove ``PRAGMA integrity_check`` and every table's row count match
   the manifest. A backup that has never been restored is a hope.
3. **Migration dry-run** -- reuse the existing dry-runs, write nothing:
   ``app.migrations.cutover.dry_run`` (source vs restored copy: plan,
   counts, checksums) and ``app.migrations.runner`` in ``dry-run``
   mode against the restored copy (SQLite: honest no-op; the Postgres
   DDL plan is printed by the same runner on Postgres).

Safety fences, by construction:

* Every path is explicit. This module never reads ``DATABASE_URL``
  and never guesses a live database location, so it cannot back up or
  restore over production by accident.
* Restore refuses an existing destination and refuses the source
  path itself; the scratch file is the only thing ever written.
* Postgres backup/restore is *not* reimplemented here: that drill
  already exists (``deploy/backup_restore_drill.py``, pg_dump /
  pg_restore into a scratch database, see
  ``docs/POSTGRES_CUTOVER_RUNBOOK.md`` Phase 5). Pointing this module
  at a non-SQLite file is a refusal naming that drill, not a fake.

CLI (explicit paths, JSON report, exit 0 only when every step held):

    python -m app.ops.production_drill --source /path/to/app.db \
        --workdir /path/to/drill-scratch
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SQLITE_HEADER = b"SQLite format 3\x00"


class DrillError(RuntimeError):
    """Refusal or verification failure; nothing was overwritten."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _require_sqlite(path: Path, label: str) -> None:
    if not path.is_file():
        raise DrillError("%s not found: %s" % (label, path))
    with path.open("rb") as handle:
        header = handle.read(len(SQLITE_HEADER))
    if header != SQLITE_HEADER:
        raise DrillError(
            "%s is not a SQLite database file: %s. Postgres backup/"
            "restore is deploy/backup_restore_drill.py (docs/"
            "POSTGRES_CUTOVER_RUNBOOK.md Phase 5); this drill is "
            "local/test SQLite only." % (label, path))


def table_counts(path: Path) -> Dict[str, int]:
    """Row count per user table (sqlite_* bookkeeping excluded)."""
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        names = [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {name: int(conn.execute(
            'SELECT COUNT(*) FROM "%s"' % name.replace('"', '""')
        ).fetchone()[0]) for name in names}
    finally:
        conn.close()


def integrity_ok(path: Path) -> bool:
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        rows = [row[0] for row in conn.execute("PRAGMA integrity_check")]
        return rows == ["ok"]
    finally:
        conn.close()


def backup_sqlite(source: str, destination: str) -> Dict[str, Any]:
    """Online-backup *source* to *destination* + sidecar + manifest.

    Refuses a missing/non-SQLite source, an existing destination and
    destination == source. The source is opened read-only.
    """
    src, dst = Path(source), Path(destination)
    _require_sqlite(src, "backup source")
    if dst.exists():
        raise DrillError("backup destination already exists: %s" % dst)
    if src.resolve() == dst.resolve():
        raise DrillError("backup destination must differ from the source")
    dst.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect("file:%s?mode=ro" % src, uri=True)
    try:
        dst_conn = sqlite3.connect(str(dst))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()
    if not integrity_ok(dst):
        raise DrillError("backup failed integrity_check: %s" % dst)
    manifest = {"source": str(src), "backup": str(dst),
                "sha256": _sha256(dst), "tables": table_counts(dst)}
    Path(str(dst) + ".sha256").write_text(
        "%s  %s\n" % (manifest["sha256"], dst.name), encoding="utf-8")
    Path(str(dst) + ".manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    return manifest


def restore_sqlite(backup: str, scratch: str) -> Dict[str, Any]:
    """Restore *backup* into the new scratch file; verify everything.

    Refuses a corrupt backup (sidecar mismatch), an existing scratch
    destination, and scratch == backup. Writes only the scratch file.
    """
    bak, dst = Path(backup), Path(scratch)
    _require_sqlite(bak, "backup")
    if dst.exists():
        raise DrillError(
            "restore destination already exists (refusing to "
            "overwrite; pick a fresh scratch path): %s" % dst)
    if bak.resolve() == dst.resolve():
        raise DrillError("restore destination must differ from the backup")
    sidecar = Path(str(bak) + ".sha256")
    if sidecar.is_file():
        recorded = sidecar.read_text(encoding="utf-8").split()[0]
        if recorded != _sha256(bak):
            raise DrillError(
                "backup checksum mismatch (corrupt or tampered): %s" % bak)
    manifest_path = Path(str(bak) + ".manifest.json")
    manifest = (json.loads(manifest_path.read_text(encoding="utf-8"))
                if manifest_path.is_file() else None)
    dst.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect("file:%s?mode=ro" % bak, uri=True)
    try:
        dst_conn = sqlite3.connect(str(dst))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()
    if not integrity_ok(dst):
        raise DrillError("restored copy failed integrity_check: %s" % dst)
    counts = table_counts(dst)
    if manifest is not None and counts != manifest.get("tables"):
        raise DrillError(
            "restored row counts differ from the backup manifest: "
            "restored=%s manifest=%s" % (counts, manifest.get("tables")))
    return {"backup": str(bak), "restored": str(dst),
            "integrity": "ok", "tables": counts,
            "checksum_verified": sidecar.is_file()}


def migration_dry_run(source: str, restored: str) -> Dict[str, Any]:
    """Existing dry-runs only; writes nothing to either database.

    Cutover dry-run plans a copy of *source* into *restored* (counts +
    checksums, ``match`` stays ``None`` = not compared/written); the
    migration runner dry-run prints its planned DDL (SQLite no-op).
    """
    from ..db import make_engine
    from ..migrations import cutover, runner

    src_engine = make_engine("sqlite:///%s" % source)
    dst_engine = make_engine("sqlite:///%s" % restored)
    try:
        report = cutover.dry_run(src_engine, dst_engine)
        lines: List[str] = []
        code = runner.run(dst_engine, mode="dry-run", out=lines.append)
    finally:
        src_engine.dispose()
        dst_engine.dispose()
    return {"cutover_mode": report.mode, "cutover_ok": report.ok,
            "tables": len(report.tables),
            "total_source_rows": sum(t.source_rows for t in report.tables),
            "unknown_source_tables": report.unknown_source_tables,
            "runner_exit": code, "runner_output": lines}


def run_drill(source: str, workdir: str) -> Dict[str, Any]:
    """Backup -> restore-to-scratch -> migration dry-run, one report.

    *workdir* must be fresh/empty of drill files: existing backup or
    scratch files are a refusal (see backup/restore), so a drill can
    never silently reuse yesterday's backup and call it today's.
    """
    work = Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    backup_path = work / "drill-backup.db"
    scratch_path = work / "drill-restored.db"
    manifest = backup_sqlite(source, str(backup_path))
    restored = restore_sqlite(str(backup_path), str(scratch_path))
    if restored["tables"] != manifest["tables"]:
        raise DrillError("drill restore counts differ from the source")
    dry = migration_dry_run(source, str(scratch_path))
    if dry["unknown_source_tables"]:
        raise DrillError(
            "migration dry-run found table(s) this codebase does not "
            "know (would be silently dropped by a cutover): %s"
            % ", ".join(dry["unknown_source_tables"]))
    if not dry["cutover_ok"] or dry["runner_exit"] != 0:
        raise DrillError("migration dry-run failed: %s" % dry)
    return {"ok": True, "source": str(source),
            "backup": manifest, "restore": restored,
            "migration_dry_run": dry}


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.ops.production_drill",
        description="Local/test SQLite backup + restore + migration "
                    "dry-run drill. Explicit paths only; never reads "
                    "DATABASE_URL, never overwrites an existing file.")
    parser.add_argument("--source", required=True,
                        help="local/test SQLite database file to drill")
    parser.add_argument("--workdir", required=True,
                        help="scratch directory for backup + restored copy")
    args = parser.parse_args(argv)
    try:
        report = run_drill(os.path.abspath(args.source),
                           os.path.abspath(args.workdir))
    except DrillError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
