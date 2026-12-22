"""Add and backfill agents.gender + agents.voice.

Idempotent on SQLite and PostgreSQL: adds missing columns, then repairs every
existing row from its name so no male agent keeps the old hardcoded female
voice and no row is left blank. Run automatically at application boot.
"""
from __future__ import annotations

from typing import List

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from ..voice.profiles import resolve_voice_profile

_COLUMNS = {
    "gender": "ALTER TABLE agents ADD COLUMN gender VARCHAR(16) NOT NULL DEFAULT ''",
    "voice": "ALTER TABLE agents ADD COLUMN voice VARCHAR(32) NOT NULL DEFAULT ''",
}


def apply(engine: Engine) -> List[str]:
    inspector = inspect(engine)
    if "agents" not in inspector.get_table_names():
        return []
    existing = {column["name"] for column in inspector.get_columns("agents")}
    added: List[str] = []
    with engine.begin() as conn:
        for name, ddl in _COLUMNS.items():
            if name not in existing:
                conn.execute(text(ddl))
                added.append(name)
        rows = conn.execute(text(
            "SELECT id, name, gender, voice FROM agents")).all()
        for row in rows:
            gender, voice = resolve_voice_profile(
                row.name or "", row.gender or "", row.voice or "")
            if (row.gender or "") != gender or (row.voice or "") != voice:
                conn.execute(text(
                    "UPDATE agents SET gender = :gender, voice = :voice WHERE id = :id"),
                    {"gender": gender, "voice": voice, "id": row.id})
    return added


if __name__ == "__main__":
    from ..db import engine as _engine

    print("agent_voice migration added:", apply(_engine))
