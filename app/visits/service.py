"""Site-visit lifecycle service.

All rules live here; routes only translate the typed errors to HTTP:
``NotFoundError`` -> 404, ``PastSlotError``/``ValidationError`` -> 422,
``ConflictError``/``InvalidTransitionError`` -> 409.  Every lookup
carries an explicit tenant predicate: a lead, property or visit that
belongs to another tenant is indistinguishable from a missing one.

Lifecycle: ``scheduled`` -> ``completed`` | ``no_show`` | ``cancelled``
(terminal).  Re-applying the same terminal state is idempotent;
moving between different terminal states is a 409.  Only a scheduled
visit can be rescheduled, to a future slot that no other visit for the
same lead + property already occupies.  Booking a slot whose previous
visit was cancelled reactivates that row (the unique constraint on
tenant+lead+property+slot makes a second row impossible anyway).
Every mutation writes an audit event + outbox event in the same
transaction; nothing here sends a message.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import engine
from ..leads import Lead
from ..models import AuditEvent, EventOutbox, Tenant, utcnow
from ..properties.schema import ensure_tables as _ensure_schema_tables
from . import VISIT_OUTCOMES, VISIT_STATUSES, Property, SiteVisit

MAX_LIMIT = 200


class VisitError(Exception):
    """Base class for site-visit domain errors."""


class NotFoundError(VisitError):
    """Lead/property/visit missing or owned by another tenant."""


class PastSlotError(VisitError):
    """Slot is not in the future."""


class ConflictError(VisitError):
    """Same lead + property + slot already booked, or property not active."""


class InvalidTransitionError(VisitError):
    """Lifecycle transition not allowed from the visit's current status."""


class ValidationError(VisitError):
    """Field values failed domain validation (-> 422)."""


def ensure_tables(bind: Any = None) -> None:
    """Create missing tables and add missing columns to existing ones.

    Lead/Property included: the visit's foreign keys point at them and
    they may not exist yet on a fresh database.
    """
    _ensure_schema_tables(bind if bind is not None else engine, [
        Tenant.__table__, Lead.__table__, Property.__table__,
        SiteVisit.__table__, AuditEvent.__table__, EventOutbox.__table__,
    ])


def _as_naive_utc(value: datetime) -> datetime:
    """Normalise to naive UTC for storage/comparison.

    A naive input is assumed to already be UTC.
    """
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def visit_dict(visit: SiteVisit) -> Dict[str, Any]:
    return {
        "id": visit.id,
        "tenant_id": visit.tenant_id,
        "lead_id": visit.lead_id,
        "property_id": visit.property_id,
        "slot_at": _iso(visit.slot_at),
        "status": visit.status or "scheduled",
        "outcome_note": visit.outcome_note or "",
        "created_at": _iso(visit.created_at),
        "updated_at": _iso(visit.updated_at or visit.created_at),
    }


def _emit(db: Session, tenant_id: int, action: str, visit: SiteVisit) -> None:
    payload = {"visit_id": visit.id, "lead_id": visit.lead_id,
               "property_id": visit.property_id, "status": visit.status,
               "slot_at": _iso(visit.slot_at)}
    db.add(AuditEvent(tenant_id=tenant_id, actor="api", action=action,
                      target="visit:%d" % visit.id,
                      meta=json.dumps(payload, ensure_ascii=False)))
    db.add(EventOutbox(tenant_id=tenant_id, kind=action,
                       payload=json.dumps(payload, ensure_ascii=False)))


def _get_visit(db: Session, tenant_id: int, visit_id: int) -> SiteVisit:
    visit = db.scalar(select(SiteVisit).where(
        SiteVisit.id == visit_id, SiteVisit.tenant_id == tenant_id))
    if visit is None:
        raise NotFoundError("visit not found")
    return visit


def _future_slot(slot_at: datetime) -> datetime:
    slot = _as_naive_utc(slot_at)
    if slot <= _as_naive_utc(utcnow()):
        raise PastSlotError("slot_at must be in the future")
    return slot


def _slot_occupant(db: Session, tenant_id: int, lead_id: int,
                   property_id: int, slot: datetime,
                   exclude_visit_id: Optional[int] = None) -> Optional[SiteVisit]:
    stmt = select(SiteVisit).where(
        SiteVisit.tenant_id == tenant_id,
        SiteVisit.lead_id == lead_id,
        SiteVisit.property_id == property_id,
        SiteVisit.slot_at == slot)
    if exclude_visit_id is not None:
        stmt = stmt.where(SiteVisit.id != exclude_visit_id)
    return db.scalar(stmt)


def book_visit(
    db: Session,
    tenant_id: int,
    lead_id: int,
    property_id: int,
    slot_at: datetime,
) -> SiteVisit:
    ensure_tables(db.get_bind())
    lead = db.scalar(select(Lead).where(
        Lead.id == lead_id, Lead.tenant_id == tenant_id))
    if lead is None:
        raise NotFoundError("lead not found")
    prop = db.scalar(select(Property).where(
        Property.id == property_id, Property.tenant_id == tenant_id))
    if prop is None:
        raise NotFoundError("property not found")
    if (prop.status or "active") != "active":
        raise ConflictError("property is not active")

    slot = _future_slot(slot_at)
    existing = _slot_occupant(db, tenant_id, lead_id, property_id, slot)
    if existing is not None:
        if existing.status == "cancelled":
            # Same lead+property+slot identity: reactivate the cancelled
            # row instead of fighting the unique constraint.
            existing.status = "scheduled"
            existing.outcome_note = ""
            db.flush()
            _emit(db, tenant_id, "visit.booked", existing)
            db.commit()
            return existing
        raise ConflictError("site visit already booked for this lead, property and slot")

    visit = SiteVisit(
        tenant_id=tenant_id, lead_id=lead_id, property_id=property_id,
        slot_at=slot, status="scheduled")
    db.add(visit)
    try:
        db.flush()
        _emit(db, tenant_id, "visit.booked", visit)
        db.commit()
    except IntegrityError:  # unique constraint lost a race with a twin booking
        db.rollback()
        raise ConflictError(
            "site visit already booked for this lead, property and slot") from None
    return visit


def get_visit(db: Session, tenant_id: int, visit_id: int) -> SiteVisit:
    ensure_tables(db.get_bind())
    return _get_visit(db, tenant_id, visit_id)


def _property_active(db: Session, tenant_id: int, property_id: int) -> bool:
    prop = db.scalar(select(Property).where(
        Property.id == property_id, Property.tenant_id == tenant_id))
    return prop is not None and (prop.status or "active") == "active"


def reschedule_visit(db: Session, tenant_id: int, visit_id: int,
                     slot_at: datetime) -> SiteVisit:
    ensure_tables(db.get_bind())
    visit = _get_visit(db, tenant_id, visit_id)
    if visit.status != "scheduled":
        raise InvalidTransitionError(
            "only a scheduled visit can be rescheduled (status is %s)" % visit.status)
    if not _property_active(db, tenant_id, visit.property_id):
        # Sold/archived since booking: the visit can still be cancelled
        # or marked no_show, but never moved to a new slot.
        raise ConflictError("property is not active")
    slot = _future_slot(slot_at)
    if slot == _as_naive_utc(visit.slot_at):
        return visit  # no-op reschedule to the same slot
    occupant = _slot_occupant(db, tenant_id, visit.lead_id, visit.property_id,
                              slot, exclude_visit_id=visit.id)
    if occupant is not None:
        raise ConflictError("site visit already booked for this lead, property and slot")
    visit.slot_at = slot
    try:
        db.flush()
        _emit(db, tenant_id, "visit.rescheduled", visit)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError(
            "site visit already booked for this lead, property and slot") from None
    return visit


def record_outcome(db: Session, tenant_id: int, visit_id: int,
                   outcome: str, note: str = "") -> SiteVisit:
    """Move a scheduled visit to completed/no_show/cancelled."""
    ensure_tables(db.get_bind())
    outcome = (outcome or "").strip().lower()
    if outcome not in VISIT_OUTCOMES:
        raise ValidationError(
            "outcome must be one of: " + ", ".join(VISIT_OUTCOMES))
    visit = _get_visit(db, tenant_id, visit_id)
    if visit.status == outcome:
        return visit  # idempotent re-apply of the same terminal state
    if visit.status != "scheduled":
        raise InvalidTransitionError(
            "visit is already %s and cannot become %s" % (visit.status, outcome))
    if outcome == "completed" and not _property_active(
            db, tenant_id, visit.property_id):
        # A sold/archived property cannot host a completed visit;
        # cancelling or marking no_show stays allowed.
        raise ConflictError("property is not active")
    visit.status = outcome
    if note:
        visit.outcome_note = note.strip()[:2000]
    db.flush()
    _emit(db, tenant_id, "visit." + outcome, visit)
    db.commit()
    return visit


def cancel_visit(db: Session, tenant_id: int, visit_id: int,
                 note: str = "") -> SiteVisit:
    return record_outcome(db, tenant_id, visit_id, "cancelled", note)


def list_visits(
    db: Session,
    tenant_id: int,
    day: Optional[date] = None,
    *,
    lead_id: Optional[int] = None,
    property_id: Optional[int] = None,
    status: Optional[str] = None,
    limit: int = MAX_LIMIT,
    offset: int = 0,
) -> List[SiteVisit]:
    """This tenant's visits, earliest slot first.

    ``day`` (UTC) keeps the original ``GET /api/visits?day=...``
    behaviour; lead/property/status filters and a pagination guard
    (limit clamped to 1..200) are additive.
    """
    rows, _ = list_visits_page(
        db, tenant_id, day, lead_id=lead_id, property_id=property_id,
        status=status, limit=limit, offset=offset)
    return rows


def list_visits_page(
    db: Session,
    tenant_id: int,
    day: Optional[date] = None,
    *,
    lead_id: Optional[int] = None,
    property_id: Optional[int] = None,
    status: Optional[str] = None,
    limit: int = MAX_LIMIT,
    offset: int = 0,
) -> Tuple[List[SiteVisit], int]:
    ensure_tables(db.get_bind())
    if status is not None and status not in VISIT_STATUSES:
        raise ValidationError(
            "status must be one of: " + ", ".join(VISIT_STATUSES))
    limit = max(1, min(int(limit), MAX_LIMIT))
    offset = max(0, int(offset))
    stmt = select(SiteVisit).where(SiteVisit.tenant_id == tenant_id)
    if day is not None:
        start = datetime.combine(day, time.min)
        stmt = stmt.where(SiteVisit.slot_at >= start,
                          SiteVisit.slot_at < start + timedelta(days=1))
    if lead_id is not None:
        stmt = stmt.where(SiteVisit.lead_id == lead_id)
    if property_id is not None:
        stmt = stmt.where(SiteVisit.property_id == property_id)
    if status:
        stmt = stmt.where(SiteVisit.status == status)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(stmt.order_by(SiteVisit.slot_at, SiteVisit.id)
                      .limit(limit).offset(offset)).all()
    return list(rows), total
