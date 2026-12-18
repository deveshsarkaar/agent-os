"""SQLite migration: leads.status + leads.status_changed_at columns.

Idempotent hai — PRAGMA table_info(leads) dekh kar sirf missing columns
ALTER TABLE se add hote hain; doosri baar chalane par no-op.
Chalao: python -m app.migrations.lead_status
"""
from __future__ import annotations

from typing import List

from sqlalchemy import text
from sqlalchemy.engine import Engine

_COLUMNS = {
    "status": "ALTER TABLE leads ADD COLUMN status VARCHAR(32) "
              "NOT NULL DEFAULT 'new'",
    "status_changed_at": "ALTER TABLE leads ADD COLUMN "
                         "status_changed_at DATETIME",
}


def apply(engine: Engine) -> List[str]:
    """Missing lead-status columns add karo; added column names return karo."""
    if engine.dialect.name != "sqlite":
        return []
    added: List[str] = []
    with engine.begin() as conn:
        columns = {row[1] for row in
                   conn.execute(text("PRAGMA table_info(leads)"))}
        if not columns:
            return []
        for name, ddl in _COLUMNS.items():
            if name not in columns:
                conn.execute(text(ddl))
                added.append(name)
    return added


if __name__ == "__main__":
    from ..db import engine as _engine

    print("lead_status migration added:", apply(_engine))
