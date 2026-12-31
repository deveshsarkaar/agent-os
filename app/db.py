"""Database session, declarative base and the tenant-isolation guard.

Tenant isolation model
----------------------
A session is *bound* to exactly one tenant (see :func:`bind_tenant`, called by
``app.security.resolve_tenant`` once the tenant has been resolved from the
authenticated user's memberships, or from the explicit demo tenant in demo
mode).  From that moment, for every tenant-owned table:

* ORM ``SELECT`` statements get a ``tenant_id = <bound>`` loader criterion
  injected automatically, so a forgotten predicate can never widen the result
  set to another tenant's rows (asking for another tenant's row by id simply
  returns "not found");
* ORM ``UPDATE`` / ``DELETE`` statements get the same predicate appended;
* flushed inserts/updates whose ``tenant_id`` disagrees with the bound tenant
  raise :class:`TenantIsolationError` instead of writing across tenants, and
  a missing ``tenant_id`` is filled in from the bound tenant;
* tenant-owned tables that have no registered ORM model in ``app.models``
  (the decision-layer tables) cannot be auto-filtered, so the guard *raises*
  in development when such a query runs without an explicit tenant predicate.

Sessions that were never bound (background worker claiming tasks across
tenants, demo seeding, registration) are system sessions and are not filtered;
request handling must always bind before touching tenant data.

Postgres row-level security (second layer, M-PROD-03)
-----------------------------------------------------
On Postgres the same boundary is also enforced by the database itself
(``app.migrations.postgres_rls``): every table in :data:`RLS_TENANT_TABLES`
gets a ``tenant_isolation`` policy keyed on the transaction-local settings
``app.tenant_id`` / ``app.system`` that this module maintains:

* bound session -> ``app.tenant_id=<id>``, ``app.system=0``: the database
  itself denies other tenants' rows, including raw SQL in that transaction;
* guard enabled but no tenant bound -> both settings deny: no rows;
* never-bound session -> ``app.system=1``: a trusted *system* session (worker
  claiming tasks across tenants, seeding, registration, public lead intake
  that resolves its tenant by slug, and identity resolution inside
  ``resolve_tenant`` before it binds). This is the same trust boundary the
  ORM guard above already had; request handling must still bind first;
* a connection that sets neither setting (psql, another service, a leaked
  DSN) is denied by the policy: a missing/empty/garbage ``app.tenant_id``
  yields no rows, never an error and never all rows.

SQLite has no RLS: every context hook below is a dialect-checked no-op there
and the ORM guard remains the only layer, exactly as before.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator, Optional

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker, with_loader_criteria
from sqlalchemy.sql import visitors

from .config import settings


def normalize_database_url(url: str) -> str:
    """Return a SQLAlchemy URL with an explicit driver.

    Hosted Postgres providers hand out ``postgres://`` / ``postgresql://``
    URLs with no driver; SQLAlchemy would then pick the legacy psycopg2
    dialect, which is not installed. Pin those to psycopg (v3) instead —
    install it with ``pip install "psycopg[binary]"`` when moving to
    Postgres (see docs/POSTGRES_MIGRATION.md). SQLite and already-explicit
    URLs pass through unchanged.
    """
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def make_engine(url: str):
    """Create an engine for SQLite (default) or Postgres, same code path."""
    normalized = normalize_database_url(url)
    if normalized.startswith("sqlite"):
        return create_engine(normalized, pool_pre_ping=True,
                             connect_args={"check_same_thread": False})
    return create_engine(normalized, pool_pre_ping=True)


engine = make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class TenantIsolationError(RuntimeError):
    """Raised when a query or write would cross the bound tenant boundary."""


# Tenant tables the ORM guard auto-filters via registered models, plus the
# decision-layer tables it protects by requiring an explicit predicate.
TENANT_TABLES = frozenset({
    "memberships",
    "agents",
    "agent_permissions",
    "workflow_runs",
    "task_runs",
    "approvals",
    "audit_events",
    "event_outbox",
    "usage_records",
    "meetings",
    "meeting_turns",
    "decision_policies",
    "decision_metrics",
})

# Every table that carries a tenant_id, discovered from the models
# (app.models, app.leads, app.properties, app.visits, app.followup,
# app.budgets, app.brain.store, app.decisions.store). Postgres RLS policies
# cover this full set; tests/test_rls_postgres.py proves it still matches the
# metadata, so a new tenant table cannot silently miss its policy. The ORM
# guard also write-guards and update/delete-filters this full set, and
# injects a tenant predicate into top-level selects on the tables that have
# no registered model (leads, properties, ...).
RLS_TENANT_TABLES = TENANT_TABLES | frozenset({
    "brain_documents",
    "tenant_budgets",
    "lead_touches",
    "follow_up_tasks",
    "leads",
    "properties",
    "site_visits",
    "mcp_servers",
    "mcp_tool_permissions",
    # M4 real-estate deep flows (app.realestate)
    "re_projects",
    "re_units",
    "re_price_sheets",
    "re_channel_partners",
    "re_lead_assignments",
    "re_commissions",
    "re_reminders",
    "re_leases",
    "re_rent_invoices",
    "re_maintenance_tickets",
    "re_scheduled_replies",
    "re_portal_leads",
    "re_portal_intake_events",
    # P3 presales intelligence (app.presales)
    "lead_enrichments",
    "presales_agents",
    "visit_reminders",
    # P1 presales speed-to-lead (app.presales)
    "presales_call_attempts",
    "presales_outbound_queue",
    "presales_brochures",
    "presales_whatsapp_sessions",
    # P4 presales CRM write-back (app.presales)
    "crm_activities",
    "crm_outbox",
    # Speed-to-lead chain (app.speed_to_lead)
    "stl_leads",
    "stl_queue_items",
})

# Transaction-local Postgres settings the RLS policy reads (see module
# docstring). Names are part of the migration contract; do not rename one
# side without the other.
RLS_TENANT_SETTING = "app.tenant_id"
RLS_SYSTEM_SETTING = "app.system"

# tablename -> ORM model class, populated by app.models at import time.
# This is only a cache/seed: tenant_model_for() also discovers models from
# Base.registry, so a tenant model imported through any path (leads,
# properties, realestate, tool_safety, ...) is auto-filtered even when
# app.models never registered it and regardless of import order.
_TENANT_MODELS = {}

# Decision-layer tables keep their long-standing contract: a predicate-free
# query raises instead of being silently rewritten (see _tenant_guard).
PREDICATE_REQUIRED_TABLES = frozenset({"decision_policies", "decision_metrics"})

# Every module that defines ORM models. register_all_models() is the one
# canonical list; migration/cutover/RLS code must call it instead of keeping
# a private copy that can drift when a model module is added.
_MODEL_MODULES = (
    "models",
    "brain.store",
    "budgets",
    "decisions.store",
    "followup",
    "leads",
    "presales",
    "speed_to_lead",
    "properties",
    "realestate",
    "visits",
    "tool_safety.mcp_registry",
)

_current_tenant_id: ContextVar[Optional[int]] = ContextVar("current_tenant_id", default=None)


def register_tenant_models(models) -> None:
    """Register ORM models the guard can auto-filter (called from app.models)."""
    for model in models:
        _TENANT_MODELS[model.__tablename__] = model


def register_all_models() -> tuple:
    """Import every model-bearing module; return sorted metadata tables.

    Import-order independent and idempotent: whichever entry point runs
    first (app boot, migration runner, cutover, a test importing only
    ``app.db``), afterwards ``Base.metadata`` holds every table and every
    tenant model is discoverable by the guard. Without this, ``init_db``
    alone created only the core + real-estate tables and silently missed
    leads/properties/visits/followup/budgets/brain/decisions/mcp tables.
    """
    import importlib

    for name in _MODEL_MODULES:
        importlib.import_module("." + name, __package__)
    return tuple(sorted(Base.metadata.tables))


def tenant_model_for(table_name: str):
    """ORM model class for a tenant table, or None if not imported yet.

    Discovery goes through ``Base.registry`` (populated when a model class
    is defined), so registration does not depend on app.models having run
    its explicit register_tenant_models() call or on import order.
    """
    model = _TENANT_MODELS.get(table_name)
    if model is not None:
        return model
    for mapper in Base.registry.mappers:
        cls = mapper.class_
        if getattr(cls, "__tablename__", None) == table_name \
                and hasattr(cls, "tenant_id"):
            _TENANT_MODELS[table_name] = cls
            return cls
    return None


def tenant_tables_in_metadata() -> frozenset:
    """Tenant tables (carrying tenant_id) in the live metadata."""
    return frozenset(
        name for name, table in Base.metadata.tables.items()
        if "tenant_id" in table.c)


def current_tenant_id() -> Optional[int]:
    return _current_tenant_id.get()


def _desired_rls_context(session: Session):
    """(app.tenant_id, app.system) values this session's state requires."""
    tenant_id = session.info.get("tenant_id")
    if tenant_id is not None:
        return (str(int(tenant_id)), "0")
    if session.info.get("tenant_guard"):
        return ("", "0")  # guard on, nobody bound: deny, do not leak
    return ("", "1")  # trusted system session (worker/seed/registration/...)


def _apply_rls_context(session: Session, connection=None) -> None:
    """Push the desired RLS context into the current transaction (Postgres).

    Transaction-local (``set_config(..., true)``), so it can never leak to
    the next borrower of a pooled connection: commit/rollback clears it and
    the ``after_begin`` hook re-applies it for the next transaction. No-op on
    SQLite and on sessions with no bind.
    """
    try:
        bind = connection if connection is not None else session.get_bind()
    except Exception:  # noqa: BLE001 - unbound session: nothing to push to
        return
    if bind is None or bind.dialect.name != "postgresql":
        return
    desired = _desired_rls_context(session)
    if connection is None and session.info.get("_rls_context") == desired:
        return
    conn = connection if connection is not None else session.connection()
    conn.execute(
        text("SELECT set_config(:tenant_setting, :tenant_value, true), "
             "set_config(:system_setting, :system_value, true)"),
        {"tenant_setting": RLS_TENANT_SETTING, "tenant_value": desired[0],
         "system_setting": RLS_SYSTEM_SETTING, "system_value": desired[1]})
    session.info["_rls_context"] = desired


@event.listens_for(Session, "after_begin")
def _rls_context_on_begin(session, transaction, connection) -> None:
    # Every new transaction starts with the settings cleared (they are
    # transaction-local), so re-apply from session state each time. This is
    # what makes commit-then-keep-querying inside one request stay bound.
    if connection.dialect.name != "postgresql":
        return
    session.info.pop("_rls_context", None)
    _apply_rls_context(session, connection=connection)


def bind_tenant(db: Session, tenant_id: int) -> int:
    """Bind ``db`` to ``tenant_id`` for the rest of the request.

    Already-loaded rows are expired so an identity-map hit can never hand back
    another tenant's row without going through the filtered query path.
    """
    tenant_id = int(tenant_id)
    db.info["tenant_id"] = tenant_id
    db.info["tenant_guard"] = True
    _current_tenant_id.set(tenant_id)
    # Identity resolution may already have run queries in this transaction as
    # a system session; flip the database context to the bound tenant now,
    # mid-transaction, so nothing after the bind can see another tenant.
    _apply_rls_context(db)
    db.expire_all()
    return tenant_id


def enable_tenant_guard(db: Session, tenant_id: Optional[int] = None) -> None:
    """Turn the guard on for ``db`` (optionally binding a tenant at once)."""
    db.info["tenant_guard"] = True
    if tenant_id is not None:
        bind_tenant(db, tenant_id)
    else:
        _apply_rls_context(db)  # guard on, unbound: database denies too


@contextmanager
def tenant_scope(db: Session, tenant_id: int) -> Iterator[int]:
    """Bind ``db`` to ``tenant_id`` inside the block, restoring afterwards."""
    previous = db.info.get("tenant_id")
    previous_guard = db.info.get("tenant_guard", False)
    previous_ctx = _current_tenant_id.get()
    bind_tenant(db, tenant_id)
    try:
        yield tenant_id
    finally:
        if previous is None:
            db.info.pop("tenant_id", None)
        else:
            db.info["tenant_id"] = previous
        db.info["tenant_guard"] = previous_guard
        _current_tenant_id.set(previous_ctx)
        _apply_rls_context(db)  # restore previous tenant / system / deny
        db.expire_all()


def _statement_tables(statement):
    tables = []
    get_froms = getattr(statement, "get_final_froms", None)
    if get_froms is not None:
        tables.extend(get_froms())
    table = getattr(statement, "table", None)
    if table is not None:
        tables.append(table)
    # Unwrap joins/subqueries down to plain tables.
    plain = []
    for item in tables:
        for node in visitors.iterate(item):
            name = getattr(node, "name", None)
            if name in RLS_TENANT_TABLES and hasattr(node, "c"):
                plain.append(node)
    return plain


def _has_tenant_predicate(statement, table) -> bool:
    whereclause = getattr(statement, "whereclause", None)
    if whereclause is None:
        return False
    for node in visitors.iterate(whereclause):
        if getattr(node, "key", None) == "tenant_id" and getattr(node, "table", None) is table:
            return True
    return False


@event.listens_for(Session, "do_orm_execute")
def _tenant_guard(execute_state) -> None:
    session = execute_state.session
    # Keep the database RLS context in step with session state even when it
    # changed without bind_tenant: resolve_tenant pops the guard/tenant to
    # read the user's memberships (system context), then binds (tenant
    # context). Without this sync a tenant switch inside one transaction
    # would still see only the previously bound tenant's memberships.
    _apply_rls_context(session)
    if not session.info.get("tenant_guard"):
        return
    statement = execute_state.statement
    tenant_tables = _statement_tables(statement)
    if not tenant_tables:
        return
    bound = session.info.get("tenant_id")
    if bound is None:
        raise TenantIsolationError(
            "tenant-owned table queried without a bound tenant: %s"
            % ", ".join(sorted({t.name for t in tenant_tables})))
    if execute_state.is_select:
        options = []
        # Tables named directly in FROM can take an injected predicate;
        # tables buried in a join/subquery cannot, so those still rely on
        # the caller's predicate (and on RLS itself on Postgres).
        get_froms = getattr(statement, "get_final_froms", None)
        direct = list(get_froms()) if get_froms is not None else []
        for table in tenant_tables:
            if _has_tenant_predicate(statement, table):
                continue
            if table.name in PREDICATE_REQUIRED_TABLES:
                # Decision-layer tables: by long-standing contract a
                # predicate-free query raises instead of being silently
                # rewritten, even though their models are registered.
                raise TenantIsolationError(
                    "query on %s without a tenant predicate" % table.name)
            model = tenant_model_for(table.name)
            if model is not None:
                # Loader criteria reach tables buried in joins/subqueries
                # too -- a plain WHERE injection cannot, which is how a
                # join on an unregistered tenant table (leads, re_*, ...)
                # used to leak other tenants' rows on SQLite.
                options.append(with_loader_criteria(
                    model, model.tenant_id == bound, include_aliases=True))
            elif any(table is item for item in direct):
                # leads/properties/site_visits/...: inject the predicate
                # so e.g. db.get(Lead, other_tenants_id) reads as missing.
                statement = statement.where(table.c.tenant_id == bound)
        if options:
            statement = statement.options(*options)
        execute_state.statement = statement
    elif execute_state.is_update or execute_state.is_delete:
        for table in tenant_tables:
            if not _has_tenant_predicate(statement, table):
                statement = statement.where(table.c.tenant_id == bound)
        execute_state.statement = statement


@event.listens_for(Session, "before_flush")
def _tenant_write_guard(session, flush_context, instances) -> None:
    bound = session.info.get("tenant_id")
    if bound is None or not session.info.get("tenant_guard"):
        return
    for obj in list(session.new) + list(session.dirty):
        table = getattr(obj, "__tablename__", None)
        if table not in RLS_TENANT_TABLES or not hasattr(obj, "tenant_id"):
            continue
        if obj.tenant_id is None:
            obj.tenant_id = bound
        elif int(obj.tenant_id) != int(bound):
            raise TenantIsolationError(
                "write to %s for tenant %s while bound to tenant %s"
                % (table, obj.tenant_id, bound))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _ensure_tenant_pack_key_column(bind_engine) -> None:
    """Add tenants.pack_key to a pre-existing SQLite DB (create_all won't)."""
    if bind_engine.dialect.name != "sqlite":
        return
    with bind_engine.begin() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(tenants)"))}
        if columns and "pack_key" not in columns:
            conn.execute(text(
                "ALTER TABLE tenants ADD COLUMN pack_key VARCHAR(80) DEFAULT ''"))


def init_db(bind_engine=None) -> None:
    # Register every model-bearing module before create_all, not just
    # app.models: otherwise tables whose module nobody imported yet
    # (brain_documents, presales_*, crm_*, stl_*, mcp_*, ...) are
    # silently missing from a fresh database and only appear if import
    # order happened to load them first. Single canonical registry:
    # register_all_models() above.
    register_all_models()

    target = bind_engine if bind_engine is not None else engine
    Base.metadata.create_all(bind=target)
    _ensure_tenant_pack_key_column(target)
    if target.dialect.name == "postgresql":
        # RLS policies are part of the schema on Postgres. The table owner
        # (or a superuser) applies them idempotently here; a least-privilege
        # app role cannot run the DDL, so it only verifies they already
        # exist and boot fails closed with instructions if they do not.
        # See docs/POSTGRES_MIGRATION.md (roles + rollback).
        from .migrations.postgres_rls import ensure_rls

        ensure_rls(target)
