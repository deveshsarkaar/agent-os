"""SQLite migration: agents.specialist column.

Idempotent hai — PRAGMA table_info(agents) dekh kar sirf missing column
ALTER TABLE se add hota hai; doosri baar chalane par no-op.
Chalao: python -m app.migrations.agency_specialist
"""
from __future__ import annotations

from typing import List

from sqlalchemy import text
from sqlalchemy.engine import Engine

_COLUMNS = {
    "specialist": "ALTER TABLE agents ADD COLUMN specialist VARCHAR(120) "
                  "NOT NULL DEFAULT ''",
}


def apply(engine: Engine) -> List[str]:
    """Missing agents.specialist column add karo; added names return karo."""
    if engine.dialect.name != "sqlite":
        return []
    added: List[str] = []
    with engine.begin() as conn:
        columns = {row[1] for row in
                   conn.execute(text("PRAGMA table_info(agents)"))}
        if not columns:
            return []
        for name, ddl in _COLUMNS.items():
            if name not in columns:
                conn.execute(text(ddl))
                added.append(name)
    return added


if __name__ == "__main__":
    from ..db import engine as _engine

    print("agency_specialist migration added:", apply(_engine))
