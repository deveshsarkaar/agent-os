"""Property inventory service: tenant-scoped CRUD over PropertyListing.

Every query carries an explicit ``tenant_id`` predicate (``properties``
is not in the db guard's auto-filtered table set), and another tenant's
row is indistinguishable from a missing one (``NotFoundError`` -> 404).
Mutations write an audit event + outbox event in the same transaction.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..models import AuditEvent, EventOutbox
from . import PROPERTY_STATUSES, PropertyListing
from .schema import ensure_property_schema

MAX_LIMIT = 100


class PropertyError(Exception):
    """Base class for property domain errors."""


class NotFoundError(PropertyError):
    """Property missing or owned by another tenant."""


class ValidationError(PropertyError):
    """Field values failed domain validation (-> 422)."""


def _clean(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def validate_fields(fields: Dict[str, Any], *, partial: bool) -> Dict[str, Any]:
    """Normalise/validate create (``partial=False``) or patch fields.

    ``locality`` is accepted as an alias of ``area``; giving both with
    different values is a 422 rather than a silent pick.
    """
    fields = dict(fields)
    locality = _clean(fields.pop("locality", None))
    area = _clean(fields.get("area"))
    if locality and area and locality.casefold() != area.casefold():
        raise ValidationError("area and locality disagree")
    if locality:
        fields["area"] = locality
    elif "area" in fields:
        fields["area"] = area

    out: Dict[str, Any] = {}
    for key in ("title", "area", "city", "property_type", "description"):
        if key in fields and fields[key] is not None:
            out[key] = _clean(fields[key])
    for key in ("price", "bhk", "bathrooms", "area_sqft"):
        if key in fields:
            out[key] = fields[key]
    if "status" in fields and fields["status"] is not None:
        out["status"] = _clean(fields["status"]).lower()

    if not partial or "title" in out:
        if not out.get("title"):
            raise ValidationError("title must be non-empty")
    if not partial or "area" in out:
        if not out.get("area"):
            raise ValidationError("area/locality must be non-empty")
    if not partial or "price" in out:
        if not isinstance(out.get("price"), int) or isinstance(out.get("price"), bool) \
                or out["price"] <= 0:
            raise ValidationError("price must be a positive integer")
    if not partial or "bhk" in out:
        if not isinstance(out.get("bhk"), int) or isinstance(out.get("bhk"), bool) \
                or out["bhk"] < 1:
            raise ValidationError("bhk must be at least 1")
    if out.get("bathrooms") is not None and out["bathrooms"] < 0:
        raise ValidationError("bathrooms must be at least 0")
    if out.get("area_sqft") is not None and out["area_sqft"] <= 0:
        raise ValidationError("area_sqft must be positive")
    if "status" in out and out["status"] not in PROPERTY_STATUSES:
        raise ValidationError(
            "status must be one of: " + ", ".join(PROPERTY_STATUSES))
    if not partial:
        out.setdefault("city", "")
        out.setdefault("property_type", "")
        out.setdefault("description", "")
        out.setdefault("status", "active")
    return out


def property_dict(prop: PropertyListing) -> Dict[str, Any]:
    created = prop.created_at
    updated = prop.updated_at or created
    return {
        "id": prop.id,
        "tenant_id": prop.tenant_id,
        "title": prop.title,
        "area": prop.area,
        "locality": prop.area,
        "city": prop.city or "",
        "property_type": prop.property_type or "",
        "price": prop.price,
        "bhk": prop.bhk,
        "bathrooms": prop.bathrooms,
        "area_sqft": prop.area_sqft,
        "description": prop.description or "",
        "status": prop.status or "active",
        "created_at": created.isoformat() if created else None,
        "updated_at": updated.isoformat() if updated else None,
    }


def _emit(db: Session, tenant_id: int, action: str, prop: PropertyListing) -> None:
    payload = {"property_id": prop.id, "title": prop.title,
               "status": prop.status, "price": prop.price}
    db.add(AuditEvent(tenant_id=tenant_id, actor="api", action=action,
                      target="property:%d" % prop.id,
                      meta=json.dumps(payload, ensure_ascii=False)))
    db.add(EventOutbox(tenant_id=tenant_id, kind=action,
                       payload=json.dumps(payload, ensure_ascii=False)))


def _get(db: Session, tenant_id: int, property_id: int) -> PropertyListing:
    prop = db.scalar(select(PropertyListing).where(
        PropertyListing.id == property_id,
        PropertyListing.tenant_id == tenant_id))
    if prop is None:
        raise NotFoundError("property not found")
    return prop


def create_property(db: Session, tenant_id: int,
                    fields: Dict[str, Any]) -> PropertyListing:
    ensure_property_schema(db.get_bind())
    values = validate_fields(fields, partial=False)
    prop = PropertyListing(tenant_id=tenant_id, **values)
    db.add(prop)
    db.flush()
    _emit(db, tenant_id, "property.created", prop)
    db.commit()
    return prop


def get_property(db: Session, tenant_id: int, property_id: int) -> PropertyListing:
    ensure_property_schema(db.get_bind())
    return _get(db, tenant_id, property_id)


def update_property(db: Session, tenant_id: int, property_id: int,
                    fields: Dict[str, Any]) -> PropertyListing:
    ensure_property_schema(db.get_bind())
    if not fields:
        raise ValidationError("no fields to update")
    values = validate_fields(fields, partial=True)
    if not values:
        raise ValidationError("no fields to update")
    prop = _get(db, tenant_id, property_id)
    for key, value in values.items():
        setattr(prop, key, value)
    db.flush()
    _emit(db, tenant_id, "property.updated", prop)
    db.commit()
    return prop


def archive_property(db: Session, tenant_id: int,
                     property_id: int) -> PropertyListing:
    """Soft-archive (status='archived'); idempotent, never a hard delete."""
    ensure_property_schema(db.get_bind())
    prop = _get(db, tenant_id, property_id)
    if prop.status != "archived":
        prop.status = "archived"
        db.flush()
        _emit(db, tenant_id, "property.archived", prop)
        db.commit()
    return prop


def list_properties(
    db: Session,
    tenant_id: int,
    *,
    status: Optional[str] = None,
    area: Optional[str] = None,
    city: Optional[str] = None,
    property_type: Optional[str] = None,
    bhk: Optional[int] = None,
    min_price: Optional[int] = None,
    max_price: Optional[int] = None,
    q: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> Tuple[List[PropertyListing], int]:
    """This tenant's inventory, filtered, newest first, with total count."""
    ensure_property_schema(db.get_bind())
    if status is not None and status not in PROPERTY_STATUSES:
        raise ValidationError(
            "status must be one of: " + ", ".join(PROPERTY_STATUSES))
    limit = max(1, min(int(limit), MAX_LIMIT))
    offset = max(0, int(offset))
    stmt = select(PropertyListing).where(PropertyListing.tenant_id == tenant_id)
    if status:
        stmt = stmt.where(PropertyListing.status == status)
    if area:
        stmt = stmt.where(func.lower(PropertyListing.area) == area.strip().lower())
    if city:
        stmt = stmt.where(func.lower(PropertyListing.city) == city.strip().lower())
    if property_type:
        stmt = stmt.where(
            func.lower(PropertyListing.property_type) == property_type.strip().lower())
    if bhk is not None:
        stmt = stmt.where(PropertyListing.bhk == bhk)
    if min_price is not None:
        stmt = stmt.where(PropertyListing.price >= min_price)
    if max_price is not None:
        stmt = stmt.where(PropertyListing.price <= max_price)
    if q and q.strip():
        needle = "%" + q.strip().lower() + "%"
        stmt = stmt.where(or_(
            func.lower(PropertyListing.title).like(needle),
            func.lower(PropertyListing.area).like(needle),
            func.lower(PropertyListing.city).like(needle)))
    total = int(db.scalar(
        select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(stmt.order_by(
        PropertyListing.created_at.desc(), PropertyListing.id.desc())
        .limit(limit).offset(offset)).all()
    return list(rows), total


def active_for_match(db: Session, tenant_id: int, budget: int) -> List[PropertyListing]:
    """Active listings of this tenant inside the match price band."""
    ensure_property_schema(db.get_bind())
    return list(db.scalars(select(PropertyListing).where(
        PropertyListing.tenant_id == tenant_id,
        PropertyListing.status == "active",
        PropertyListing.price * 100 >= budget * 85,
        PropertyListing.price * 100 <= budget * 115)).all())

