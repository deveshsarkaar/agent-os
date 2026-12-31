"""Tenant-scoped audit export (JSON/CSV), paginated, redacted.

The caller resolves the tenant from the authenticated membership
(app.security.resolve_tenant); this module only ever queries that one
tenant_id, so tenant A cannot export tenant B even with a forged
header/parameter. meta is parsed and secret/PII-redacted; CSV cells
are formula-injection guarded.
"""
import csv
import io
import json
from datetime import datetime, timezone

from sqlalchemy import func, select

from ..models import AuditEvent
from .logging_ext import redact_pii

MAX_LIMIT = 1000
FIELDS = ("id", "tenant_id", "actor", "action", "target", "meta",
          "created_at")


def _parse_meta(raw: str):
    try:
        parsed = json.loads(raw or "{}")
    except (ValueError, TypeError):
        return redact_pii(str(raw or ""))
    return redact_pii(parsed)


def serialize(event: AuditEvent) -> dict:
    created = event.created_at
    if created is not None and created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return {
        "id": event.id,
        "tenant_id": event.tenant_id,
        "actor": redact_pii(event.actor or ""),
        "action": event.action,
        "target": redact_pii(event.target or ""),
        "meta": _parse_meta(event.meta),
        "created_at": created.isoformat() if created else None,
    }


def query_audit(db, tenant_id: int, *, date_from: datetime = None,
                date_to: datetime = None, action: str = "",
                actor: str = "", limit: int = 100, offset: int = 0):
    """Return (rows, total) for exactly one tenant, newest first."""
    limit = max(1, min(int(limit), MAX_LIMIT))
    offset = max(0, int(offset))
    where = [AuditEvent.tenant_id == tenant_id]
    if date_from is not None:
        where.append(AuditEvent.created_at >= date_from)
    if date_to is not None:
        where.append(AuditEvent.created_at < date_to)
    if action:
        where.append(AuditEvent.action == action)
    if actor:
        where.append(AuditEvent.actor == actor)
    total = int(db.scalar(
        select(func.count()).select_from(AuditEvent).where(*where)) or 0)
    events = db.scalars(
        select(AuditEvent).where(*where)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .limit(limit).offset(offset)).all()
    return [serialize(event) for event in events], total


def _csv_cell(value) -> str:
    text = value if isinstance(value, str) else json.dumps(
        value, ensure_ascii=False, default=str)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        text = "'" + text  # spreadsheet formula-injection guard
    return text


def to_csv(rows) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(FIELDS)
    for row in rows:
        writer.writerow([_csv_cell(row.get(field, "")) for field in FIELDS])
    return buffer.getvalue()
