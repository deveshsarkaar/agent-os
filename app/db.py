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


# Every table that carries a tenant_id and must never leak across tenants.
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

# tablename -> ORM model class, populated by app.models at import time.
_TENANT_MODELS = {}

_current_tenant_id: ContextVar[Optional[int]] = ContextVar("current_tenant_id", default=None)


def register_tenant_models(models) -> None:
    """Register ORM models the guard can auto-filter (called from app.models)."""
    for model in models:
        _TENANT_MODELS[model.__tablename__] = model


def current_tenant_id() -> Optional[int]:
    return _current_tenant_id.get()


def bind_tenant(db: Session, tenant_id: int) -> int:
    """Bind ``db`` to ``tenant_id`` for the rest of the request.

    Already-loaded rows are expired so an identity-map hit can never hand back
    another tenant's row without going through the filtered query path.
    """
    tenant_id = int(tenant_id)
    db.info["tenant_id"] = tenant_id
    db.info["tenant_guard"] = True
    _current_tenant_id.set(tenant_id)
    db.expire_all()
    return tenant_id


def enable_tenant_guard(db: Session, tenant_id: Optional[int] = None) -> None:
    """Turn the guard on for ``db`` (optionally binding a tenant at once)."""
    db.info["tenant_guard"] = True
    if tenant_id is not None:
        bind_tenant(db, tenant_id)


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
            if name in TENANT_TABLES and hasattr(node, "c"):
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
        for table in tenant_tables:
            model = _TENANT_MODELS.get(table.name)
            if model is None:
                if not _has_tenant_predicate(statement, table):
                    raise TenantIsolationError(
                        "query on %s without a tenant predicate" % table.name)
            elif not _has_tenant_predicate(statement, table):
                options.append(with_loader_criteria(
                    model, model.tenant_id == bound, include_aliases=True))
        if options:
            execute_state.statement = statement.options(*options)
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
        if table not in TENANT_TABLES or not hasattr(obj, "tenant_id"):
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
    from . import models  # noqa: F401  (register mappers)

    target = bind_engine if bind_engine is not None else engine
    Base.metadata.create_all(bind=target)
    _ensure_tenant_pack_key_column(target)
