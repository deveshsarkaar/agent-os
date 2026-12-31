"""Shared helpers for the real-estate deep flows: errors, validation,
schema bootstrap, audit emission and reminder generation."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..leads import Lead
from ..models import AuditEvent, EventOutbox, Tenant
from ..properties import PropertyListing
from ..properties.schema import ensure_tables
from . import REALESTATE_TABLES, Reminder


class RealEstateError(Exception):
    """Base domain error; ``status_code`` is what routes answer."""

    status_code = 422


class NotFoundError(RealEstateError):
    """Row missing or owned by another tenant (indistinguishable)."""

    status_code = 404


class ValidationError(RealEstateError):
    status_code = 422


class ConflictError(RealEstateError):
    status_code = 409


def ensure_schema(db: Session) -> None:
    """Create/upgrade every real-estate table (idempotent, additive).

    Reuses the properties package's portable ensure pattern, so a
    pre-existing database gains missing columns in place on SQLite and
    PostgreSQL alike; the migration runner's create_all covers fresh
    installs because ``app.models`` imports this package.
    """
    tables = [Tenant.__table__, Lead.__table__, PropertyListing.__table__,
              AuditEvent.__table__, EventOutbox.__table__]
    tables += [model.__table__ for model in REALESTATE_TABLES]
    ensure_tables(db.get_bind(), tables)


def clean(value: Any, limit: int = 500) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def require_text(fields: Dict[str, Any], key: str, limit: int = 200) -> str:
    value = clean(fields.get(key), limit)
    if not value:
        raise ValidationError("%s must be non-empty" % key)
    return value


def opt_text(fields: Dict[str, Any], key: str, limit: int = 500,
             default: str = "") -> str:
    if key not in fields or fields[key] is None:
        return default
    return clean(fields[key], limit)


def require_int(fields: Dict[str, Any], key: str, *, minimum: int,
                maximum: Optional[int] = None) -> int:
    value = fields.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError("%s must be an integer" % key)
    if value < minimum or (maximum is not None and value > maximum):
        raise ValidationError("%s out of range" % key)
    return value


def opt_int(fields: Dict[str, Any], key: str, *, minimum: int = 0,
            maximum: Optional[int] = None,
            default: Optional[int] = None) -> Optional[int]:
    if key not in fields or fields[key] is None:
        return default
    return require_int(fields, key, minimum=minimum, maximum=maximum)


def opt_bool(fields: Dict[str, Any], key: str, default: bool = False) -> bool:
    if key not in fields or fields[key] is None:
        return default
    if not isinstance(fields[key], bool):
        raise ValidationError("%s must be a boolean" % key)
    return fields[key]


def choice(fields: Dict[str, Any], key: str, allowed: Sequence[str],
           default: Optional[str] = None) -> str:
    value = clean(fields.get(key), 60).lower() or (default or "")
    if value not in allowed:
        raise ValidationError(
            "%s must be one of: %s" % (key, ", ".join(allowed)))
    return value


def parse_date(value: Any, key: str = "date") -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    text = clean(value, 10)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValidationError("%s must be YYYY-MM-DD" % key) from None


def opt_date(fields: Dict[str, Any], key: str) -> Optional[str]:
    if key not in fields or fields[key] is None or fields[key] == "":
        return None
    return parse_date(fields[key], key).isoformat()


def parse_datetime(value: Any, key: str = "datetime") -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        text = clean(value, 64)
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            raise ValidationError("%s must be ISO 8601" % key) from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    if value.tzinfo is None:  # SQLite hands back naive UTC
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def bps_of(amount: int, bps: int) -> int:
    """``bps`` basis points of ``amount`` rupees, rounded half-up."""
    return (amount * bps + 5000) // 10000


def get_row(db: Session, model: Any, tenant_id: int, row_id: Any,
            label: str) -> Any:
    if isinstance(row_id, bool) or not isinstance(row_id, int):
        raise NotFoundError("%s not found" % label)
    row = db.scalar(select(model).where(
        model.id == row_id, model.tenant_id == tenant_id))
    if row is None:
        raise NotFoundError("%s not found" % label)
    return row


def emit(db: Session, tenant_id: int, action: str, target: str,
         payload: Dict[str, Any]) -> None:
    """Audit + outbox in the caller's transaction (same as properties)."""
    db.add(AuditEvent(tenant_id=tenant_id, actor="api", action=action,
                      target=target,
                      meta=json.dumps(payload, ensure_ascii=False)))
    db.add(EventOutbox(tenant_id=tenant_id, kind=action,
                       payload=json.dumps(payload, ensure_ascii=False)))


def page(limit: Any, offset: Any) -> Any:
    try:
        limit = max(1, min(int(limit), 100))
        offset = max(0, int(offset))
    except (TypeError, ValueError):
        raise ValidationError("limit/offset must be integers") from None
    return limit, offset


# --------------------------------------------------------------- reminders
DEFAULT_COMMISSION_OFFSETS = (7, 3, 0, -3)
DEFAULT_RENT_OFFSETS = (5, 1, 0, -3)


def generate_reminders(db: Session, tenant_id: int, *, kind: str,
                       entity_id: int, due_date: str, recipient_ref: str,
                       message: str,
                       offsets: Optional[Sequence[int]] = None,
                       today: Optional[date] = None) -> List[Reminder]:
    """Idempotently create reminder rows for one due date.

    Offsets are days *before* the due date (negative = overdue nudge).
    Rows whose remind_on is already past are still created when they
    fall on/after ``today`` minus the largest overdue offset, so a
    late generation does not silently lose the overdue nudge; older
    ones are skipped.  Re-running never duplicates (unique constraint
    on tenant+kind+entity+offset, checked before insert).
    """
    if kind not in ("commission", "rent"):
        raise ValidationError("unknown reminder kind")
    due = parse_date(due_date, "due_date")
    today = today or datetime.now(timezone.utc).date()
    chosen = list(offsets) if offsets is not None else list(
        DEFAULT_COMMISSION_OFFSETS if kind == "commission"
        else DEFAULT_RENT_OFFSETS)
    for offset in chosen:
        if isinstance(offset, bool) or not isinstance(offset, int) \
                or not -30 <= offset <= 60:
            raise ValidationError("reminder offsets must be integers -30..60")
    existing = {row.offset_days for row in db.scalars(select(Reminder).where(
        Reminder.tenant_id == tenant_id, Reminder.kind == kind,
        Reminder.entity_id == entity_id)).all()}
    created: List[Reminder] = []
    for offset in chosen:
        if offset in existing:
            continue
        remind_on = due - timedelta(days=offset)
        if remind_on < today - timedelta(days=30):
            continue
        row = Reminder(tenant_id=tenant_id, kind=kind, entity_id=entity_id,
                       recipient_ref=recipient_ref[:200],
                       due_date=due.isoformat(),
                       remind_on=remind_on.isoformat(), offset_days=offset,
                       message=message[:1000])
        db.add(row)
        created.append(row)
    db.flush()
    return created


def cancel_pending_reminders(db: Session, tenant_id: int, kind: str,
                             entity_id: int) -> int:
    rows = db.scalars(select(Reminder).where(
        Reminder.tenant_id == tenant_id, Reminder.kind == kind,
        Reminder.entity_id == entity_id,
        Reminder.status == "pending")).all()
    for row in rows:
        row.status = "cancelled"
    db.flush()
    return len(rows)


def reminder_dict(row: Reminder) -> Dict[str, Any]:
    return {"id": row.id, "tenant_id": row.tenant_id, "kind": row.kind,
            "entity_id": row.entity_id, "recipient_ref": row.recipient_ref,
            "due_date": row.due_date, "remind_on": row.remind_on,
            "offset_days": row.offset_days, "status": row.status,
            "message": row.message, "created_at": iso(row.created_at)}


def list_reminders(db: Session, tenant_id: int, *, kind: Optional[str] = None,
                   status: Optional[str] = None,
                   due_by: Optional[str] = None,
                   limit: int = 50, offset: int = 0) -> Any:
    """This tenant's reminders; ``due_by`` = pending and remind_on <= it
    (the queue a sender would consume -- nothing is sent here)."""
    ensure_schema(db)
    limit, offset = page(limit, offset)
    stmt = select(Reminder).where(Reminder.tenant_id == tenant_id)
    if kind:
        if kind not in ("commission", "rent"):
            raise ValidationError("kind must be commission or rent")
        stmt = stmt.where(Reminder.kind == kind)
    if due_by:
        stmt = stmt.where(Reminder.status == "pending",
                          Reminder.remind_on <= parse_date(due_by, "due_by")
                          .isoformat())
    elif status:
        if status not in ("pending", "done", "cancelled"):
            raise ValidationError("unknown reminder status")
        stmt = stmt.where(Reminder.status == status)
    rows = db.scalars(stmt.order_by(Reminder.remind_on, Reminder.id)
                      .limit(limit).offset(offset)).all()
    return list(rows)


def set_reminder_status(db: Session, tenant_id: int, reminder_id: int,
                        status: str) -> Reminder:
    ensure_schema(db)
    if status not in ("done", "cancelled", "pending"):
        raise ValidationError("unknown reminder status")
    row = get_row(db, Reminder, tenant_id, reminder_id, "reminder")
    row.status = status
    db.flush()
    emit(db, tenant_id, "realestate.reminder." + status,
         "reminder:%d" % row.id, {"kind": row.kind, "entity_id": row.entity_id})
    db.commit()
    return row


_SLUG = re.compile(r"[a-z0-9]+")


def slug(value: Optional[str]) -> str:
    return "-".join(_SLUG.findall((value or "").lower()))
