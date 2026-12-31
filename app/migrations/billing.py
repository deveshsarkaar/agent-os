"""Additive billing tables migration (M6).

Idempotent: ``create_all(checkfirst=True)`` for the five billing
tables only -- existing tables/data are untouched and a second run is
a no-op. Works on SQLite and Postgres; on Postgres run it (or the
full ``python -m app.migrations.runner``) as the table owner before
starting the app, so the RLS step can policy the new tenant tables.

Chalao: python -m app.migrations.billing
"""
from __future__ import annotations

from typing import List

from sqlalchemy import inspect
from sqlalchemy.engine import Engine

_TABLES = ("tenant_subscriptions", "billing_usage_events", "invoices",
           "invoice_line_items", "licences")


def apply(engine: Engine) -> List[str]:
    """Create missing billing tables; return the names created."""
    from ..db import Base
    from .. import models  # noqa: F401  (register billing mappers)

    existing = set(inspect(engine).get_table_names())
    tables = [Base.metadata.tables[name] for name in _TABLES]
    Base.metadata.create_all(bind=engine, tables=tables, checkfirst=True)
    return [name for name in _TABLES if name not in existing]


if __name__ == "__main__":
    from ..db import engine as _engine

    print("billing migration created:", apply(_engine))
