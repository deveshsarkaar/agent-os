"""Deploy-time Postgres migration runner (M-PROD-04).

One explicit command to run **before** starting the app against Postgres,
as the table owner (or a superuser) -- the least-privilege app role cannot
run DDL, by design:

    DATABASE_URL=postgresql://<owner>:...@host/agentos \
        python -m app.migrations.runner            # create missing tables + apply RLS
    python -m app.migrations.runner --status       # check only
    python -m app.migrations.runner --dry-run      # print planned DDL, change nothing
    python -m app.migrations.runner --rollback     # drop policies, disable RLS

``python -m app.migrations`` is the same entry point.

What apply does, in order:

1. ``create_all`` for any missing tables (skip with ``--no-create-tables``
   when the schema is managed elsewhere). Existing tables/data untouched.
2. The idempotent RLS DDL from :mod:`app.migrations.postgres_rls`
   (enable + force RLS, drop-if-exists + create the ``tenant_isolation``
   policy) for every existing tenant table, in **one transaction**.
3. A verify pass; the exit code is 0 only when every tenant table exists
   and is enabled/forced/policy-protected.

Exit codes: 0 = done (or SQLite no-op / dry-run), 1 = incomplete schema,
unprotected table, missing driver, or any database error, 2 = bad flags
(argparse). Logs name tables and counts only -- never the DSN or password;
error text is redacted before printing.

Safe to re-run: every statement converges (``create_all`` skips existing
tables, policies are dropped-if-exists and recreated), so re-running after
a failure or on every deploy is the intended use. Partial failure: step 1
commits on its own, step 2 is a single transaction that rolls back whole,
so a failed run can leave tables created but policies not yet applied --
never a half-policied subset from step 2. Fix the cause (usually: not
running as the owner) and re-run. Until then the app itself fails closed
at boot as the app role (``ensure_rls`` in ``app.db.init_db``), so no
traffic is served without the database layer.

SQLite (the default) is a no-op in every mode: exit 0, nothing touched.

Not wired into container start here: the Dockerfile CMD is unchanged and
``app.main``/``app.db`` were outside this ticket's fence. Auto-running
this as an entrypoint/init step (with owner credentials kept separate
from the app role) is the follow-up; until then it is an explicit deploy
step, documented in docs/POSTGRES_MIGRATION.md.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from typing import Callable, List, Optional, Sequence
from urllib.parse import urlsplit

# Imported lazily by _rls(): postgres_rls imports app.db, which builds its
# engine at import time and raises ModuleNotFoundError when DATABASE_URL
# points at Postgres but the psycopg driver is not installed. Deferring the
# import lets main() report that boot failure cleanly (exit 1, fix named,
# no DSN) instead of dying with a traceback before argparse even runs.
postgres_rls = None


def _rls():
    global postgres_rls
    if postgres_rls is None:
        from . import postgres_rls as _module

        postgres_rls = _module
    return postgres_rls


_URL_WITH_PASSWORD = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^/@\s:]+:)[^/@\s]+@")


def redact(message: str, database_url: Optional[str] = None) -> str:
    """Strip credentials from text before it reaches a log.

    Removes the password from any ``scheme://user:password@`` URL in the
    message, plus the literal password / full URL from ``database_url``
    (default: the ``DATABASE_URL`` env var) wherever they appear bare.
    """
    text = _URL_WITH_PASSWORD.sub(r"\1***@", str(message))
    url = database_url if database_url is not None else os.environ.get("DATABASE_URL", "")
    if url:
        text = text.replace(url, "***")
        try:
            password = urlsplit(url).password
        except ValueError:
            password = None
        if password:
            text = text.replace(password, "***")
    return text


def _create_tables(engine) -> None:
    """Create any missing tables; existing schema/data are untouched."""
    from ..db import Base

    _rls()._register_all_models()
    Base.metadata.create_all(bind=engine)


def _incomplete(status, missing) -> List[str]:
    """Tenant tables that are missing or not fully RLS-protected."""
    bad = [table for table, flags in sorted(status.items())
           if not all(flags.values())]
    return bad + [table for table in missing if table not in bad]


def run(engine, mode: str = "apply", create_tables: bool = True,
        out: Callable[[str], None] = print) -> int:
    """Run one mode against ``engine``; return the process exit code."""
    if engine.dialect.name != "postgresql":
        out("migrations: DATABASE_URL is not Postgres (%s); nothing to do"
            % engine.dialect.name)
        return 0

    rls = _rls()
    if mode == "status":
        status = rls.verify(engine)
        missing = rls.missing_rls_tables(engine)
        for table, flags in sorted(status.items()):
            out("%s enabled=%s forced=%s policy=%s"
                % (table, flags["enabled"], flags["forced"], flags["policy"]))
        if missing:
            out("tables not created yet: %s" % ", ".join(missing))
        bad = _incomplete(status, missing)
        if bad or not status:
            out("migrations status: INCOMPLETE (%d tenant table(s) not "
                "protected); run `python -m app.migrations.runner` as the "
                "table owner" % len(bad))
            return 1
        out("migrations status: OK (%d tenant tables protected)" % len(status))
        return 0

    if mode == "dry-run":
        tables = rls.existing_rls_tables(engine)
        missing = rls.missing_rls_tables(engine)
        if create_tables and missing:
            out("dry-run: would create missing tables first: %s"
                % ", ".join(missing))
            tables = sorted(set(tables) | set(missing))
        elif missing:
            out("dry-run: tables not created yet (skipped, "
                "--no-create-tables): %s" % ", ".join(missing))
        statements = [statement for table in tables
                      for statement in rls.apply_statements(table)]
        for statement in statements:
            out("dry-run: %s" % statement)
        out("dry-run: %d statement(s) for %d tenant table(s); "
            "nothing changed" % (len(statements), len(tables)))
        return 0

    if mode == "rollback":
        done = rls.rollback(engine)
        out("migrations rollback done: %s" % (", ".join(done) or "no tables"))
        return 0

    # mode == "apply"
    if create_tables:
        _create_tables(engine)
    done = rls.apply(engine)
    out("migrations applied RLS to %d tenant table(s): %s"
        % (len(done), ", ".join(done) or "none"))
    status = rls.verify(engine)
    missing = rls.missing_rls_tables(engine)
    bad = _incomplete(status, missing)
    if bad or not status:
        out("migrations: INCOMPLETE after apply; not protected: %s. "
            "Re-run as the table owner (safe to re-run)."
            % (", ".join(bad) or "no tenant tables found"))
        return 1
    out("migrations: OK (%d tenant tables protected)" % len(status))
    return 0


def main(argv: Optional[Sequence[str]] = None, engine=None,
         out: Callable[[str], None] = print,
         err: Optional[Callable[[str], None]] = None) -> int:
    """CLI entry point. ``engine`` is injectable for tests."""
    if err is None:
        err = lambda message: print(message, file=sys.stderr)  # noqa: E731
    parser = argparse.ArgumentParser(
        prog="python -m app.migrations.runner",
        description="Apply Postgres schema + RLS migrations (owner role). "
                    "SQLite is a no-op.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--status", action="store_true",
                       help="check RLS coverage only; exit 1 if incomplete")
    group.add_argument("--dry-run", action="store_true",
                       help="print the planned DDL; change nothing")
    group.add_argument("--rollback", action="store_true",
                       help="drop RLS policies and disable RLS")
    parser.add_argument("--no-create-tables", action="store_true",
                        help="apply RLS only; do not create missing tables")
    args = parser.parse_args(argv)
    mode = ("status" if args.status else "dry-run" if args.dry_run
            else "rollback" if args.rollback else "apply")

    if engine is None:
        try:
            from ..db import engine as engine
        except ImportError as exc:
            # DATABASE_URL points at Postgres but the driver is missing:
            # app.db builds its engine at import, so this is the boot
            # failure M-PROD-04 ships the driver for. Name the fix, never
            # the DSN.
            err("migrations: cannot load the database driver (%s). "
                "Install it with: pip install \"psycopg[binary]>=3.2,<4\" "
                "(it is in requirements.txt; rebuild the image)."
                % redact(str(exc)))
            return 1
    try:
        return run(engine, mode=mode,
                   create_tables=not args.no_create_tables, out=out)
    except Exception as exc:  # noqa: BLE001 - CLI boundary: report + exit 1
        err("migrations: FAILED (%s): %s"
            % (type(exc).__name__, redact(str(exc))))
        err("migrations: nothing was half-applied by the RLS step (single "
            "transaction); fix the cause -- usually run as the table "
            "owner, not the app role -- and re-run (safe to re-run).")
        return 1


if __name__ == "__main__":
    sys.exit(main())
