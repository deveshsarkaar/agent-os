"""Site-visit booking service.

All rules live here; routes only translate the typed errors to HTTP:
``NotFoundError`` -> 404, ``PastSlotError`` -> 422, ``ConflictError`` -> 409.
Every lookup carries an explicit tenant predicate: a lead or property that
belongs to another tenant is indistinguishable from a missing one.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import Base, engine
from ..leads import Lead
from ..models import utcnow
from . import Property, SiteVisit


class VisitError(Exception):
    """Base class for site-visit domain errors."""


class NotFoundError(VisitError):
    """Lead/property missing or owned by another tenant."""


class PastSlotError(VisitError):
    """Slot is not in the future."""


class ConflictError(VisitError):
    """Same lead + property + slot already booked."""


def ensure_tables() -> None:
    """Lazily create the tables this package needs (Lead included: the
    visit's foreign key points at it and it may not exist yet)."""
    Base.metadata.create_all(
        bind=engine,
        tables=[Lead.__table__, Property.__table__, SiteVisit.__table__],
    )


def _as_naive_utc(value: datetime) -> datetime:
    """Normalise to naive UTC for storage/comparison.

    A naive input is assumed to already be UTC.
    """
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def visit_dict(visit: SiteVisit) -> Dict[str, Any]:
    slot = visit.slot_at
    if slot.tzinfo is None:
        slot = slot.replace(tzinfo=timezone.utc)
    return {
        "id": visit.id,
        "tenant_id": visit.tenant_id,
        "lead_id": visit.lead_id,
        "property_id": visit.property_id,
        "slot_at": slot.astimezone(timezone.utc).isoformat(),
    }


def book_visit(
    db: Session,
    tenant_id: int,
    lead_id: int,
    property_id: int,
    slot_at: datetime,
) -> SiteVisit:
    ensure_tables()
    lead = db.scalar(select(Lead).where(
        Lead.id == lead_id, Lead.tenant_id == tenant_id))
    if lead is None:
        raise NotFoundError("lead not found")
    prop = db.scalar(select(Property).where(
        Property.id == property_id, Property.tenant_id == tenant_id))
    if prop is None:
        raise NotFoundError("property not found")

    slot = _as_naive_utc(slot_at)
    if slot <= _as_naive_utc(utcnow()):
        raise PastSlotError("slot_at must be in the future")

    existing = db.scalar(select(SiteVisit).where(
        SiteVisit.tenant_id == tenant_id,
        SiteVisit.lead_id == lead_id,
        SiteVisit.property_id == property_id,
        SiteVisit.slot_at == slot,
    ))
    if existing is not None:
        raise ConflictError("site visit already booked for this lead, property and slot")

    visit = SiteVisit(
        tenant_id=tenant_id, lead_id=lead_id, property_id=property_id, slot_at=slot)
    db.add(visit)
    try:
        db.commit()
    except IntegrityError:  # unique constraint lost a race with a twin booking
        db.rollback()
        raise ConflictError(
            "site visit already booked for this lead, property and slot") from None
    return visit


def list_visits(db: Session, tenant_id: int, day: date) -> List[SiteVisit]:
    """This tenant's visits whose slot falls on ``day`` (UTC), earliest first."""
    ensure_tables()
    start = datetime.combine(day, time.min)
    end = start + timedelta(days=1)
    return list(db.scalars(select(SiteVisit).where(
        SiteVisit.tenant_id == tenant_id,
        SiteVisit.slot_at >= start,
        SiteVisit.slot_at < end,
    ).order_by(SiteVisit.slot_at, SiteVisit.id)).all())
