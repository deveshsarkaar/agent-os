"""Idempotent additive schema upgrades for the real-estate tables.

``Base.metadata.create_all`` creates a missing table but never adds a
column to a table that already exists, so an older production database
would break the moment the ORM selects a new column.  The helpers here
close that gap inside the real-estate packages (the migrations package is
outside this ticket's fence):

* create the table (checkfirst) when it does not exist yet;
* otherwise ``ALTER TABLE ... ADD COLUMN`` each missing column, with the
  column's server default so existing rows get a sane value, plus any
  missing single/multi-column index (``CREATE INDEX IF NOT EXISTS``).

Only portable SQL is emitted: types are compiled for the bound dialect,
no ``PRAGMA`` or other SQLite-only syntax, so the same code runs on
SQLite CI and PostgreSQL.  Running it twice is a no-op, and a concurrent
worker adding the same column first is treated as success.
"""
from __future__ import annotations

from typing import Any, List, Optional

from sqlalchemy import inspect, text
from sqlalchemy.schema import Column, Table

from ..db import Base
from ..models import AuditEvent, EventOutbox, Tenant
from . import PropertyListing


def _default_literal(column: Column) -> Optional[str]:
    """SQL literal for a column's scalar default, or ``None``."""
    default = column.server_default
    value = getattr(default, "arg", None) if default is not None else None
    if value is None and column.default is not None:
        value = getattr(column.default, "arg", None)
    if isinstance(value, bool) or value is None or callable(value):
        return None
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return None


def ensure_columns(bind: Any, table: Table) -> List[str]:
    """Add any missing columns/indexes of ``table``; return added columns.

    ``bind`` is an Engine (or anything ``sqlalchemy.inspect`` accepts).
    A missing table is left alone -- creation is ``create_all``'s job.
    """
    inspector = inspect(bind)
    if not inspector.has_table(table.name):
        return []
    existing = {col["name"] for col in inspector.get_columns(table.name)}
    added: List[str] = []
    for column in table.columns:
        if column.name in existing:
            continue
        parts = ["ALTER TABLE %s ADD COLUMN %s %s" % (
            table.name, column.name, column.type.compile(dialect=bind.dialect))]
        literal = _default_literal(column)
        if literal is not None:
            parts.append("DEFAULT " + literal)
            if not column.nullable:
                parts.append("NOT NULL")
        try:
            with bind.begin() as conn:
                conn.execute(text(" ".join(parts)))
        except Exception:
            # Another worker may have added it between inspect and ALTER;
            # that is success, anything else is a real failure.
            now = {col["name"] for col in inspect(bind).get_columns(table.name)}
            if column.name not in now:
                raise
            continue
        added.append(column.name)
    existing_indexes = {idx["name"] for idx in inspector.get_indexes(table.name)}
    for index in table.indexes:
        if index.name and index.name not in existing_indexes:
            columns = ", ".join(col.name for col in index.columns)
            with bind.begin() as conn:
                conn.execute(text(
                    "CREATE INDEX IF NOT EXISTS %s ON %s (%s)"
                    % (index.name, table.name, columns)))
    return added


def ensure_tables(bind: Any, tables: List[Table]) -> None:
    """Create missing tables, then add missing columns to existing ones."""
    Base.metadata.create_all(bind=bind, tables=tables)
    for table in tables:
        ensure_columns(bind, table)


def ensure_property_schema(bind: Any) -> None:
    """Properties table (+ tenant/audit/outbox parents) ready to query."""
    ensure_tables(bind, [Tenant.__table__, PropertyListing.__table__,
                         AuditEvent.__table__, EventOutbox.__table__])
