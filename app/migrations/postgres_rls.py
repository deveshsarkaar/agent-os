"""Postgres row-level security for every tenant table (M-PROD-03).

Idempotent and existing-database safe: each table gets RLS enabled and
forced, then its ``tenant_isolation`` policy is dropped-if-exists and
recreated, so re-running converges instead of erroring. Tables that do not
exist yet are skipped (reported by the CLI), never created here. SQLite is
a no-op: it has no RLS and the ORM guard in ``app.db`` stays the only layer.

Policy semantics (mirrored by :func:`policy_allows` for tests):

* ``app.system = '1'`` (trusted system session: worker, seeding,
  registration, public lead intake, identity resolution) -> allowed;
* otherwise the row's ``tenant_id`` must equal the numeric
  ``app.tenant_id`` setting;
* missing, empty or non-numeric ``app.tenant_id`` -> the CASE yields NULL,
  ``tenant_id = NULL`` is never true, so the row is denied. Deny, not an
  error: ``current_setting(..., true)`` never raises for an unset setting
  and the regex guard keeps garbage values away from the bigint cast;
* a NULL ``tenant_id`` row (columns are NOT NULL today; legacy rows only)
  is denied in tenant mode and visible only to system sessions, so it can
  be found and repaired instead of leaking to some tenant.

``FORCE ROW LEVEL SECURITY`` subjects the table owner too, but a superuser
or a role with ``BYPASSRLS`` still bypasses every policy. The application
must therefore connect as a plain role (``NOSUPERUSER NOBYPASSRLS``); see
docs/POSTGRES_MIGRATION.md for the role setup. Run this migration as the
table owner:

    DATABASE_URL=postgresql://owner:...@host/agentos \
        python -m app.migrations.postgres_rls            # apply
    python -m app.migrations.postgres_rls --verify       # check, exit 1 if incomplete
    python -m app.migrations.postgres_rls --rollback     # drop policies, disable RLS

Assumes the default ``public`` schema, like the rest of the deployment.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

from sqlalchemy import bindparam, inspect, text
from sqlalchemy.engine import Engine

from ..db import (
    PREDICATE_REQUIRED_TABLES,
    RLS_SYSTEM_SETTING,
    RLS_TENANT_SETTING,
    RLS_TENANT_TABLES,
    Base,
    register_all_models,
    tenant_model_for,
    tenant_tables_in_metadata,
)

POLICY_NAME = "tenant_isolation"

_TABLE_NAME = re.compile(r"^[a-z][a-z0-9_]*$")

# One predicate for USING (reads/updates/deletes) and WITH CHECK (writes):
# a bound session can neither see nor create another tenant's rows.
POLICY_PREDICATE = (
    "current_setting('%s', true) = '1' "
    "OR tenant_id = CASE "
    "WHEN current_setting('%s', true) ~ '^[0-9]+$' "
    "THEN current_setting('%s', true)::bigint END"
    % (RLS_SYSTEM_SETTING, RLS_TENANT_SETTING, RLS_TENANT_SETTING)
)


def policy_allows(tenant_id: Optional[int], tenant_setting: Optional[str],
                  system_setting: Optional[str]) -> bool:
    """Python mirror of POLICY_PREDICATE, for tests without a live Postgres."""
    if system_setting == "1":
        return True
    if tenant_id is None or tenant_setting is None:
        return False
    if not re.fullmatch(r"[0-9]+", tenant_setting):
        return False
    return int(tenant_id) == int(tenant_setting)


def _checked(table: str) -> str:
    if table not in RLS_TENANT_TABLES or not _TABLE_NAME.match(table):
        raise ValueError("not an RLS tenant table: %r" % table)
    return table


def apply_statements(table: str) -> List[str]:
    """Idempotent DDL that enables+forces RLS and (re)creates the policy."""
    table = _checked(table)
    return [
        'ALTER TABLE "%s" ENABLE ROW LEVEL SECURITY' % table,
        'ALTER TABLE "%s" FORCE ROW LEVEL SECURITY' % table,
        'DROP POLICY IF EXISTS %s ON "%s"' % (POLICY_NAME, table),
        'CREATE POLICY %s ON "%s" USING (%s) WITH CHECK (%s)'
        % (POLICY_NAME, table, POLICY_PREDICATE, POLICY_PREDICATE),
    ]


def rollback_statements(table: str) -> List[str]:
    """Idempotent DDL that removes the policy and disables RLS."""
    table = _checked(table)
    return [
        'DROP POLICY IF EXISTS %s ON "%s"' % (POLICY_NAME, table),
        'ALTER TABLE "%s" NO FORCE ROW LEVEL SECURITY' % table,
        'ALTER TABLE "%s" DISABLE ROW LEVEL SECURITY' % table,
    ]


def existing_rls_tables(engine: Engine) -> List[str]:
    """RLS tenant tables that actually exist in this database, sorted."""
    present = set(inspect(engine).get_table_names())
    return sorted(RLS_TENANT_TABLES & present)


def missing_rls_tables(engine: Engine) -> List[str]:
    """RLS tenant tables not in this database yet (schema incomplete)."""
    present = set(inspect(engine).get_table_names())
    return sorted(RLS_TENANT_TABLES - present)


def apply(engine: Engine) -> List[str]:
    """Apply RLS to every existing tenant table; return the tables done.

    No-op (``[]``) on SQLite. Must run as the table owner or a superuser;
    a least-privilege app role gets a permission error here by design --
    ``init_db`` routes that case through :func:`ensure_rls` instead.
    """
    if engine.dialect.name != "postgresql":
        return []
    tables = existing_rls_tables(engine)
    with engine.begin() as conn:
        for table in tables:
            for statement in apply_statements(table):
                conn.execute(text(statement))
    return tables


def rollback(engine: Engine) -> List[str]:
    """Drop the policies and disable RLS; return the tables done."""
    if engine.dialect.name != "postgresql":
        return []
    tables = existing_rls_tables(engine)
    with engine.begin() as conn:
        for table in tables:
            for statement in rollback_statements(table):
                conn.execute(text(statement))
    return tables


def verify(engine: Engine) -> Dict[str, Dict[str, bool]]:
    """Per existing tenant table: RLS enabled / forced / policy present."""
    if engine.dialect.name != "postgresql":
        return {}
    tables = existing_rls_tables(engine)
    if not tables:
        return {}
    status = {table: {"enabled": False, "forced": False, "policy": False}
              for table in tables}
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relname IN :tables"
        ).bindparams(bindparam("tables", expanding=True)),
            {"tables": tables})
        for relname, enabled, forced in rows:
            if relname in status:
                status[relname]["enabled"] = bool(enabled)
                status[relname]["forced"] = bool(forced)
        rows = conn.execute(text(
            "SELECT tablename FROM pg_policies "
            "WHERE schemaname = 'public' AND policyname = :policy "
            "AND tablename IN :tables"
        ).bindparams(bindparam("tables", expanding=True)),
            {"policy": POLICY_NAME, "tables": tables})
        for (tablename,) in rows:
            if tablename in status:
                status[tablename]["policy"] = True
    return status


def _can_apply(engine: Engine, tables: List[str]) -> bool:
    """True when the connecting role may run the RLS DDL (owner/superuser)."""
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT oid, rolsuper FROM pg_roles WHERE rolname = current_user"
        )).first()
        if row is None:
            return False
        if row[1]:
            return True
        owners = {relname: relowner for relname, relowner in conn.execute(text(
            "SELECT c.relname, c.relowner "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relname IN :tables"
        ).bindparams(bindparam("tables", expanding=True)), {"tables": tables})}
    return all(owners.get(table) == row[0] for table in tables)


def ensure_rls(engine: Engine) -> List[str]:
    """Boot-time guarantee used by ``init_db`` on Postgres.

    Owner/superuser connections apply the policies idempotently. A
    least-privilege app role cannot run DDL, so it verifies the owner
    already applied them; if any existing tenant table is unprotected,
    boot fails closed with the exact operator command instead of serving
    traffic without the database layer.
    """
    if engine.dialect.name != "postgresql":
        return []
    tables = existing_rls_tables(engine)
    if not tables:
        return []
    if _can_apply(engine, tables):
        return apply(engine)
    status = verify(engine)
    unprotected = [table for table in tables
                   if not all(status.get(table, {}).values())]
    if unprotected:
        raise RuntimeError(
            "Postgres RLS is not applied to: %s. Run "
            "`python -m app.migrations.postgres_rls` as the table owner "
            "(see docs/POSTGRES_MIGRATION.md), then restart."
            % ", ".join(unprotected))
    return tables


def _register_all_models() -> None:
    """Import every model-bearing module so create_all sees all tables.

    Delegates to the one canonical list in app.db so this module, the
    migration runner and the cutover can never drift apart.
    """
    register_all_models()


def audit_coverage() -> Dict[str, object]:
    """RLS/model-registration audit computed from the live schema.

    Every count is derived from ``Base.metadata`` after registering all
    models -- nothing is hard-coded, so adding a tenant table without
    RLS coverage (or without a discoverable ORM model) shows up here and
    fails the audit test instead of shipping silently. ``ok`` requires:
    metadata tenant tables == RLS_TENANT_TABLES, and every tenant table
    has a model the ORM guard can auto-filter (decision-layer tables
    excepted: they are model-registered but predicate-required by
    contract, listed separately).
    """
    register_all_models()
    tenant_tables = tenant_tables_in_metadata()
    model_registered = sorted(
        name for name in tenant_tables if tenant_model_for(name) is not None)
    missing_rls = sorted(tenant_tables - RLS_TENANT_TABLES)
    extra_rls = sorted(RLS_TENANT_TABLES - tenant_tables)
    without_model = sorted(set(tenant_tables) - set(model_registered))
    return {
        "ok": not missing_rls and not extra_rls and not without_model,
        "metadata_tables": len(Base.metadata.tables),
        "tenant_tables": len(tenant_tables),
        "rls_tables": len(RLS_TENANT_TABLES),
        "model_registered": model_registered,
        "model_registered_count": len(model_registered),
        "predicate_required": sorted(PREDICATE_REQUIRED_TABLES),
        "missing_rls": missing_rls,
        "extra_rls": extra_rls,
        "without_model": without_model,
    }


def dry_run_plan() -> Dict[str, object]:
    """Migration dry-run against the current schema; writes nothing.

    The statements a Postgres apply would run, per tenant table, plus
    the coverage audit. Counts come from the live schema/registry, so
    this stays correct as tables are added. No live migration is run.
    """
    audit = audit_coverage()
    statements = {table: apply_statements(table)
                  for table in sorted(RLS_TENANT_TABLES)}
    return {
        "ok": bool(audit["ok"]),
        "audit": audit,
        "tables": sorted(statements),
        "statement_count": sum(len(v) for v in statements.values()),
        "statements": statements,
        "rollback_statement_count": sum(
            len(rollback_statements(table)) for table in statements),
    }


if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--verify", action="store_true",
                       help="check policies only; exit 1 if incomplete")
    group.add_argument("--rollback", action="store_true",
                       help="drop policies and disable RLS")
    group.add_argument("--dry-run-audit", action="store_true",
                       help="audit RLS/model coverage + planned DDL "
                            "against the current schema; writes nothing, "
                            "works without a Postgres DATABASE_URL")
    args = parser.parse_args()

    if args.dry_run_audit:
        plan = dry_run_plan()
        audit = plan["audit"]
        print("postgres_rls dry-run audit: ok=%s tenant_tables=%d "
              "rls_tables=%d model_registered=%d metadata_tables=%d "
              "planned_statements=%d"
              % (plan["ok"], audit["tenant_tables"], audit["rls_tables"],
                 audit["model_registered_count"], audit["metadata_tables"],
                 plan["statement_count"]))
        for key in ("missing_rls", "extra_rls", "without_model"):
            if audit[key]:
                print("%s: %s" % (key, ", ".join(audit[key])))
        print("dry-run: nothing written; no live migration run")
        sys.exit(0 if plan["ok"] else 1)

    from ..db import engine

    if engine.dialect.name != "postgresql":
        print("postgres_rls: DATABASE_URL is not Postgres; nothing to do")
        sys.exit(0)
    if args.verify:
        status = verify(engine)
        incomplete = [t for t, flags in sorted(status.items())
                      if not all(flags.values())]
        for table, flags in sorted(status.items()):
            print(table, flags)
        missing = missing_rls_tables(engine)
        if missing:
            print("tables not created yet:", ", ".join(missing))
        sys.exit(1 if incomplete or missing else 0)
    if args.rollback:
        print("postgres_rls rollback done:", ", ".join(rollback(engine)))
        sys.exit(0)
    _register_all_models()
    Base.metadata.create_all(bind=engine)
    print("postgres_rls applied:", ", ".join(apply(engine)))
    missing = missing_rls_tables(engine)
    if missing:
        print("tables not created yet:", ", ".join(missing))
