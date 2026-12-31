"""Backup / restore drill (M7).

App-level tooling over the two supported database shapes:

* **SQLite** (pilot): consistent online copy via the sqlite3 backup
  API (never a raw file copy of a live DB), plus a JSON manifest with
  SHA-256, size and per-table row counts.
* **PostgreSQL**: ``pg_dump -Fc`` / ``pg_restore`` through an
  injectable runner. The password travels in ``PGPASSWORD`` env for
  the child process only — never in argv, never logged, and the DSN
  is redacted in every message/manifest.

The drill is the point: :func:`restore_drill` restores a backup into
a *temporary* location and verifies checksum + integrity + table
counts there. It never touches the live database. A real
:func:`restore` is dry-run by default, needs ``execute=True``, and
refuses to overwrite an existing target unless ``force=True``.
Encryption at rest is deliberately not reinvented here (no stdlib
AES): store backups on an encrypted volume / object store with SSE —
see docs/DATA_PROTECTION.md.
"""
import hashlib
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

logger = logging.getLogger("agentos.dataprotection.backup")

MANIFEST_SUFFIX = ".manifest.json"


class BackupError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sqlite_path(database_url: str) -> Path:
    # sqlite:///./agentos.db | sqlite:////abs/path.db | sqlite:///rel.db
    rest = database_url.split("sqlite:///", 1)[1]
    if rest in ("", ":memory:"):
        raise BackupError("cannot back up an in-memory SQLite database")
    return Path(rest)


def _sqlite_table_counts(path: Path) -> dict:
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        tables = [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {table: conn.execute(
            'SELECT COUNT(*) FROM "%s"' % table).fetchone()[0]
            for table in tables}
    finally:
        conn.close()


def _sqlite_integrity_ok(path: Path) -> bool:
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        return bool(row) and row[0] == "ok"
    finally:
        conn.close()


def _redacted_dsn(database_url: str) -> str:
    parsed = urlparse(database_url)
    if parsed.password:
        netloc = parsed.netloc.replace(":%s@" % parsed.password, ":[redacted]@")
        return parsed._replace(netloc=netloc).geturl()
    return database_url


def _pg_connection(database_url: str):
    """(argv connection flags, child env) — password via env only."""
    parsed = urlparse(database_url)
    env = dict(os.environ)
    if parsed.password:
        env["PGPASSWORD"] = unquote(parsed.password)
    flags = []
    if parsed.hostname:
        flags += ["-h", parsed.hostname]
    if parsed.port:
        flags += ["-p", str(parsed.port)]
    if parsed.username:
        flags += ["-U", unquote(parsed.username)]
    flags += ["-d", parsed.path.lstrip("/")]
    return flags, env


def _run(argv, env, runner=None):
    run = runner or (lambda cmd, env: subprocess.run(
        cmd, env=env, capture_output=True, text=True, timeout=3600))
    result = run(argv, env)
    if getattr(result, "returncode", 1) != 0:
        # stderr may echo connection details; keep only the tail and
        # never the password (it was never in argv to begin with).
        tail = (getattr(result, "stderr", "") or "")[-500:]
        raise BackupError("%s failed (exit %s): %s"
                          % (argv[0], result.returncode, tail.strip()))
    return result


def create_backup(database_url: str, dest_dir, runner=None,
                  now: datetime = None) -> dict:
    """Create a backup + manifest in *dest_dir*; returns the manifest."""
    now = now or datetime.now(timezone.utc)
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    if database_url.startswith("sqlite:"):
        source = _sqlite_path(database_url)
        if not source.is_file():
            raise BackupError("SQLite database not found: %s" % source)
        target = dest / ("agentos-%s.db" % stamp)
        src = sqlite3.connect("file:%s?mode=ro" % source, uri=True)
        try:
            dst = sqlite3.connect(str(target))
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        kind, counts = "sqlite", _sqlite_table_counts(target)
    elif database_url.startswith(("postgresql:", "postgres:")):
        target = dest / ("agentos-%s.dump" % stamp)
        flags, env = _pg_connection(database_url)
        _run(["pg_dump", "-Fc", "-f", str(target)] + flags, env, runner)
        kind, counts = "postgres", {}
    else:
        raise BackupError("unsupported database URL scheme: %s"
                          % _redacted_dsn(database_url).split(":", 1)[0])
    manifest = {
        "kind": kind,
        "file": target.name,
        "created_at": now.isoformat(),
        "source": _redacted_dsn(database_url),
        "sha256": _sha256(target),
        "size_bytes": target.stat().st_size,
        "table_counts": counts,
    }
    Path(str(target) + MANIFEST_SUFFIX).write_text(
        json.dumps(manifest, indent=2), encoding="utf-8")
    logger.info("backup created kind=%s file=%s size=%d",
                kind, target.name, manifest["size_bytes"])
    return manifest


def _load_manifest(backup_path: Path) -> dict:
    manifest_path = Path(str(backup_path) + MANIFEST_SUFFIX)
    if not manifest_path.is_file():
        raise BackupError("manifest not found next to %s" % backup_path.name)
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def verify_backup(backup_path) -> dict:
    """Checksum (+ SQLite integrity/counts) check. Read-only."""
    path = Path(backup_path)
    if not path.is_file():
        raise BackupError("backup not found: %s" % path)
    manifest = _load_manifest(path)
    actual = _sha256(path)
    result = {"file": path.name, "kind": manifest.get("kind"),
              "checksum_ok": actual == manifest.get("sha256"),
              "size_ok": path.stat().st_size == manifest.get("size_bytes")}
    if manifest.get("kind") == "sqlite":
        result["integrity_ok"] = _sqlite_integrity_ok(path)
        result["counts_ok"] = (
            _sqlite_table_counts(path) == manifest.get("table_counts"))
    result["ok"] = all(value for key, value in result.items()
                       if key.endswith("_ok"))
    return result


def restore_drill(backup_path, runner=None) -> dict:
    """Restore into a temp location and verify there. Live DB untouched.

    SQLite: copy to a temp file, integrity-check and compare table
    counts against the manifest. Postgres: ``pg_restore --list``
    proves the archive is readable and complete without a target DB
    (a full scratch-DB restore stays an operator step, documented).
    """
    path = Path(backup_path)
    verified = verify_backup(path)
    if not verified["ok"]:
        return {"drill_ok": False, "verify": verified,
                "detail": "backup failed verification; drill aborted"}
    manifest = _load_manifest(path)
    if manifest["kind"] == "sqlite":
        with tempfile.TemporaryDirectory(prefix="agentos-drill-") as tmp:
            restored = Path(tmp) / "restored.db"
            shutil.copyfile(path, restored)
            integrity = _sqlite_integrity_ok(restored)
            counts = _sqlite_table_counts(restored)
        ok = integrity and counts == manifest["table_counts"]
        return {"drill_ok": ok, "verify": verified,
                "restored_table_counts": counts,
                "detail": "restored to temp file; live DB untouched"}
    flags_env = dict(os.environ)
    listing = _run(["pg_restore", "--list", str(path)], flags_env, runner)
    entries = [line for line in (listing.stdout or "").splitlines()
               if line and not line.startswith(";")]
    return {"drill_ok": bool(entries), "verify": verified,
            "archive_entries": len(entries),
            "detail": "pg_restore --list readable; full scratch restore "
                      "is the documented operator step"}


def restore(backup_path, target, execute: bool = False,
            force: bool = False, runner=None) -> dict:
    """Restore *backup_path* to *target*. Dry-run unless execute=True.

    SQLite target is a file path; Postgres target is a database URL.
    Refuses to overwrite an existing SQLite file without force=True.
    Callers must stop the app first (docs/DATA_PROTECTION.md).
    """
    path = Path(backup_path)
    manifest = _load_manifest(path)
    plan = {"file": path.name, "kind": manifest["kind"],
            "target": (_redacted_dsn(str(target))
                       if manifest["kind"] == "postgres" else str(target)),
            "dry_run": not execute, "restored": False}
    if not execute:
        return plan
    verified = verify_backup(path)
    if not verified["ok"]:
        raise BackupError("refusing to restore unverified backup %s"
                          % path.name)
    if manifest["kind"] == "sqlite":
        destination = Path(target)
        if destination.exists() and not force:
            raise BackupError(
                "target %s exists; pass force=True to overwrite"
                % destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
    else:
        flags, env = _pg_connection(str(target))
        _run(["pg_restore", "--clean", "--if-exists", "-d",
              flags[-1]] + flags[:-2] + [str(path)], env, runner)
    plan["restored"] = True
    logger.info("restore executed kind=%s file=%s",
                manifest["kind"], path.name)
    return plan


def main(argv=None) -> int:  # pragma: no cover - thin CLI wrapper
    """CLI: backup | verify | drill | restore (restore dry-run default)."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Backup / verify / restore drill (restore is "
                    "dry-run unless --execute)")
    sub = parser.add_subparsers(dest="command", required=True)
    backup_cmd = sub.add_parser("backup")
    backup_cmd.add_argument("--dest-dir", required=True)
    for name in ("verify", "drill"):
        sub.add_parser(name).add_argument("backup_file")
    restore_cmd = sub.add_parser("restore")
    restore_cmd.add_argument("backup_file")
    restore_cmd.add_argument("--target", required=True,
                             help="SQLite file path or Postgres URL")
    restore_cmd.add_argument("--execute", action="store_true")
    restore_cmd.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "backup":
        from ..config import settings

        result = create_backup(settings.database_url, args.dest_dir)
    elif args.command == "verify":
        result = verify_backup(args.backup_file)
    elif args.command == "drill":
        result = restore_drill(args.backup_file)
    else:
        result = restore(args.backup_file, args.target,
                         execute=args.execute, force=args.force)
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
