#!/usr/bin/env python3
"""Postgres backup / restore drill (Batch 2, M1). Stdlib only.

Wraps pg_dump / pg_restore / psql so the drill that proves backups
actually restore is one repeatable, dry-run-safe command instead of
folklore. See docs/POSTGRES_CUTOVER_RUNBOOK.md for when to run it.

    # Print the exact commands, run nothing (default for every mode):
    python deploy/backup_restore_drill.py drill \
        --source-url postgresql://<owner>:...@host/agentos \
        --scratch-url postgresql://<owner>:...@host/agentos_drill \
        --backup-file /backups/agentos.dump
    # Actually back up, restore into the scratch database, verify:
    ... drill ... --execute
    # Just a backup / just a restore:
    python deploy/backup_restore_drill.py backup --source-url ... \
        --backup-file /backups/agentos.dump --execute
    python deploy/backup_restore_drill.py restore --scratch-url ... \
        --backup-file /backups/agentos.dump --execute

Safety rules, enforced before anything runs:

* dry-run by default; ``--execute`` is required to run any external tool;
* the password never appears in argv or logs -- it is passed to the
  tools via the ``PGPASSWORD`` environment variable only;
* restore refuses to target the same database name as the source
  (``--allow-same-database`` overrides, for a real disaster restore);
* restore verifies the backup's SHA-256 sidecar (``<file>.sha256``,
  written by backup mode) when present, and refuses on mismatch;
* every command runs without a shell, ``--exit-on-error`` on restore.

URLs default to ``$DATABASE_URL`` (source) and ``$DRILL_SCRATCH_URL``
(scratch). The scratch database must already exist and be disposable:
restore uses ``--clean --if-exists`` inside it.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
from typing import Callable, List, Optional, Sequence, Tuple
from urllib.parse import parse_qsl, unquote, urlsplit

# Default post-restore proof: schema landed and tenant tables are readable.
DEFAULT_VERIFY_QUERIES = (
    "SELECT count(*) FROM information_schema.tables "
    "WHERE table_schema = 'public'",
    "SELECT count(*) FROM tenants",
    "SELECT count(*) FROM leads",
)

_URL_WITH_PASSWORD = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^/@\s:]+:)[^/@\s]+@")


def redact(message: str) -> str:
    return _URL_WITH_PASSWORD.sub(r"\1***@", str(message))


class DrillError(RuntimeError):
    pass


def parse_pg_url(url: str) -> dict:
    """Split a Postgres URL into connection parts (password kept separate)."""
    parts = urlsplit(url)
    if parts.scheme not in ("postgres", "postgresql", "postgresql+psycopg"):
        raise DrillError("not a Postgres URL (scheme %r)" % parts.scheme)
    database = unquote(parts.path.lstrip("/"))
    if not database:
        raise DrillError("Postgres URL has no database name")
    query = dict(parse_qsl(parts.query))
    return {
        "host": parts.hostname or "localhost",
        "port": str(parts.port or 5432),
        "user": unquote(parts.username or ""),
        "password": unquote(parts.password or ""),
        "database": database,
        "sslmode": query.get("sslmode", ""),
    }


def _conn_args(conn: dict) -> List[str]:
    args = ["-h", conn["host"], "-p", conn["port"], "-d", conn["database"]]
    if conn["user"]:
        args += ["-U", conn["user"]]
    return args


def _env(conn: dict, base_env: Optional[dict] = None) -> dict:
    env = dict(os.environ if base_env is None else base_env)
    if conn["password"]:
        env["PGPASSWORD"] = conn["password"]
    else:
        env.pop("PGPASSWORD", None)
    if conn["sslmode"]:
        env["PGSSLMODE"] = conn["sslmode"]
    return env


def backup_command(conn: dict, backup_file: str) -> List[str]:
    """pg_dump custom-format archive (restorable selectively, compressed)."""
    return ["pg_dump", *_conn_args(conn), "-Fc", "--no-owner",
            "--no-privileges", "-f", backup_file]


def list_command(backup_file: str) -> List[str]:
    return ["pg_restore", "--list", backup_file]


def restore_command(conn: dict, backup_file: str) -> List[str]:
    return ["pg_restore", *_conn_args(conn), "--clean", "--if-exists",
            "--no-owner", "--no-privileges", "--exit-on-error", backup_file]


def verify_command(conn: dict, query: str) -> List[str]:
    return ["psql", *_conn_args(conn), "-v", "ON_ERROR_STOP=1",
            "-t", "-A", "-c", query]


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_sidecar(backup_file: str) -> str:
    checksum = sha256_file(backup_file)
    with open(backup_file + ".sha256", "w", encoding="utf-8") as handle:
        handle.write("%s  %s\n" % (checksum, os.path.basename(backup_file)))
    return checksum


def verify_sidecar(backup_file: str) -> Optional[str]:
    """Check the .sha256 sidecar if present; return checksum or None."""
    sidecar = backup_file + ".sha256"
    if not os.path.exists(sidecar):
        return None
    with open(sidecar, encoding="utf-8") as handle:
        expected = handle.read().split()[0].strip().lower()
    actual = sha256_file(backup_file)
    if actual != expected:
        raise DrillError(
            "backup checksum mismatch for %s (sidecar %s, actual %s); "
            "refusing to restore a corrupt/altered archive"
            % (backup_file, expected[:12], actual[:12]))
    return actual


# A runner takes (argv, env) and returns (returncode, stdout, stderr).
Runner = Callable[[List[str], dict], Tuple[int, str, str]]


def _subprocess_runner(argv: List[str], env: dict) -> Tuple[int, str, str]:
    proc = subprocess.run(argv, env=env, capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def plan(mode: str, source: Optional[dict], scratch: Optional[dict],
         backup_file: str,
         verify_queries: Sequence[str] = DEFAULT_VERIFY_QUERIES
         ) -> List[Tuple[str, List[str], dict]]:
    """Ordered (label, argv, env) steps for a mode; runs nothing."""
    steps: List[Tuple[str, List[str], dict]] = []
    if mode in ("backup", "drill"):
        steps.append(("backup", backup_command(source, backup_file),
                      _env(source)))
    if mode in ("restore", "drill"):
        steps.append(("list-archive", list_command(backup_file), _env(scratch)))
        steps.append(("restore", restore_command(scratch, backup_file),
                      _env(scratch)))
        for query in verify_queries:
            steps.append(("verify", verify_command(scratch, query),
                          _env(scratch)))
    return steps


def run(mode: str, source_url: str = "", scratch_url: str = "",
        backup_file: str = "", execute: bool = False,
        allow_same_database: bool = False,
        verify_queries: Sequence[str] = DEFAULT_VERIFY_QUERIES,
        runner: Optional[Runner] = None,
        out: Callable[[str], None] = print) -> int:
    """Run (or, by default, only print) one drill mode. Returns exit code."""
    if runner is None:
        runner = _subprocess_runner
    if not backup_file:
        raise DrillError("--backup-file is required")
    source = parse_pg_url(source_url) if source_url else None
    scratch = parse_pg_url(scratch_url) if scratch_url else None
    if mode in ("backup", "drill") and source is None:
        raise DrillError("--source-url (or $DATABASE_URL) is required")
    if mode in ("restore", "drill") and scratch is None:
        raise DrillError("--scratch-url (or $DRILL_SCRATCH_URL) is required")
    if (source is not None and scratch is not None
            and source["database"] == scratch["database"]
            and source["host"] == scratch["host"]
            and not allow_same_database):
        raise DrillError(
            "scratch database %r is the source database; restore would "
            "overwrite live data. Use a disposable scratch database "
            "(--allow-same-database only for a real disaster restore)"
            % scratch["database"])

    steps = plan(mode, source, scratch, backup_file, verify_queries)
    for label, argv, _env_map in steps:
        out("%s%s: %s" % ("" if execute else "dry-run ", label,
                          " ".join(redact(a) for a in argv)))
    if not execute:
        out("dry-run: nothing executed; re-run with --execute")
        return 0

    if mode in ("restore", "drill") and mode == "restore":
        # In drill mode the backup was just written by us; its sidecar is
        # checked after the backup step below instead.
        checksum = verify_sidecar(backup_file)
        if checksum:
            out("backup checksum verified: %s" % checksum[:12])
    for label, argv, env in steps:
        code, stdout, stderr = runner(argv, env)
        if code != 0:
            raise DrillError("%s failed (exit %d): %s"
                             % (label, code, redact(stderr.strip())[:500]))
        if label == "backup":
            checksum = write_sidecar(backup_file)
            out("backup written: %s (sha256 %s)"
                % (backup_file, checksum[:12]))
            if mode == "drill":
                verify_sidecar(backup_file)
        elif label == "list-archive":
            entries = [line for line in stdout.splitlines()
                       if line and not line.startswith(";")]
            out("archive readable: %d entr(ies)" % len(entries))
            if not entries:
                raise DrillError("backup archive lists no entries")
        elif label == "verify":
            out("verify ok: %s" % stdout.strip().splitlines()[-1]
                if stdout.strip() else "verify ok")
        else:
            out("%s ok" % label)
    out("drill %s: OK" % mode)
    return 0


def main(argv: Optional[Sequence[str]] = None,
         out: Callable[[str], None] = print,
         err: Optional[Callable[[str], None]] = None) -> int:
    if err is None:
        err = lambda message: print(message, file=sys.stderr)  # noqa: E731
    parser = argparse.ArgumentParser(
        prog="backup_restore_drill.py",
        description="Postgres backup/restore drill (dry-run by default).")
    parser.add_argument("mode", choices=("backup", "restore", "drill"))
    parser.add_argument("--source-url",
                        default=os.environ.get("DATABASE_URL", ""))
    parser.add_argument("--scratch-url",
                        default=os.environ.get("DRILL_SCRATCH_URL", ""))
    parser.add_argument("--backup-file", required=True)
    parser.add_argument("--execute", action="store_true",
                        help="actually run pg_dump/pg_restore/psql")
    parser.add_argument("--allow-same-database", action="store_true",
                        help="disaster restore only: allow scratch == source")
    parser.add_argument("--verify-query", action="append", default=None,
                        help="post-restore psql query (repeatable; "
                             "replaces the defaults)")
    args = parser.parse_args(argv)
    try:
        return run(args.mode, source_url=args.source_url,
                   scratch_url=args.scratch_url,
                   backup_file=args.backup_file, execute=args.execute,
                   allow_same_database=args.allow_same_database,
                   verify_queries=(args.verify_query
                                   or DEFAULT_VERIFY_QUERIES),
                   out=out)
    except DrillError as exc:
        err("backup-restore-drill: REFUSED/FAILED: %s" % redact(str(exc)))
        return 1
    except OSError as exc:  # missing pg_dump binary, unwritable file, ...
        err("backup-restore-drill: FAILED (%s): %s"
            % (type(exc).__name__, redact(str(exc))))
        return 1


if __name__ == "__main__":
    sys.exit(main())
