"""Builder/developer projects, inventory units and versioned price sheets."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import (
    PROJECT_STATUSES, UNIT_STATUSES,
    BuilderProject, InventoryUnit, PriceSheet,
)
from .common import (
    ValidationError, bps_of, choice, clean, emit, ensure_schema, get_row,
    iso, opt_date, opt_int, opt_text, page, require_int, require_text,
)

# Sold is terminal except archive; archived can be relisted.
UNIT_TRANSITIONS = {
    "available": {"blocked", "booked", "sold", "archived"},
    "blocked": {"available", "booked", "archived"},
    "booked": {"sold", "available", "archived"},
    "sold": {"archived"},
    "archived": {"available"},
}


def project_dict(row: BuilderProject) -> Dict[str, Any]:
    return {"id": row.id, "tenant_id": row.tenant_id,
            "builder_name": row.builder_name, "name": row.name,
            "city": row.city, "locality": row.locality,
            "rera_id": row.rera_id, "status": row.status,
            "possession_date": row.possession_date,
            "created_at": iso(row.created_at), "updated_at": iso(row.updated_at)}


def unit_dict(row: InventoryUnit) -> Dict[str, Any]:
    return {"id": row.id, "tenant_id": row.tenant_id,
            "project_id": row.project_id, "unit_code": row.unit_code,
            "tower": row.tower, "floor": row.floor, "bhk": row.bhk,
            "carpet_sqft": row.carpet_sqft, "facing": row.facing,
            "status": row.status, "base_price": row.base_price,
            "created_at": iso(row.created_at), "updated_at": iso(row.updated_at)}


def price_sheet_dict(row: PriceSheet) -> Dict[str, Any]:
    return {"id": row.id, "tenant_id": row.tenant_id,
            "project_id": row.project_id, "version": row.version,
            "status": row.status, "effective_from": row.effective_from,
            "base_rate_per_sqft": row.base_rate_per_sqft,
            "floor_rise_per_floor": row.floor_rise_per_floor,
            "plc_amount": row.plc_amount,
            "clubhouse_amount": row.clubhouse_amount,
            "parking_amount": row.parking_amount, "gst_bps": row.gst_bps,
            "notes": row.notes, "created_at": iso(row.created_at),
            "updated_at": iso(row.updated_at)}


# ---------------------------------------------------------------- projects
def create_project(db: Session, tenant_id: int,
                   fields: Dict[str, Any]) -> BuilderProject:
    ensure_schema(db)
    row = BuilderProject(
        tenant_id=tenant_id,
        builder_name=require_text(fields, "builder_name"),
        name=require_text(fields, "name"),
        city=opt_text(fields, "city", 120),
        locality=opt_text(fields, "locality", 120),
        rera_id=opt_text(fields, "rera_id", 80),
        status=choice(fields, "status", PROJECT_STATUSES, "launching"),
        possession_date=opt_date(fields, "possession_date"))
    db.add(row)
    db.flush()
    emit(db, tenant_id, "realestate.project.created", "project:%d" % row.id,
         {"name": row.name, "builder_name": row.builder_name})
    db.commit()
    return row


def get_project(db: Session, tenant_id: int, project_id: int) -> BuilderProject:
    ensure_schema(db)
    return get_row(db, BuilderProject, tenant_id, project_id, "project")


def list_projects(db: Session, tenant_id: int, *, status: Optional[str] = None,
                  city: Optional[str] = None, limit: int = 50,
                  offset: int = 0) -> Tuple[List[BuilderProject], int]:
    ensure_schema(db)
    limit, offset = page(limit, offset)
    stmt = select(BuilderProject).where(BuilderProject.tenant_id == tenant_id)
    if status:
        if status not in PROJECT_STATUSES:
            raise ValidationError("unknown project status")
        stmt = stmt.where(BuilderProject.status == status)
    if city:
        stmt = stmt.where(func.lower(BuilderProject.city) == city.strip().lower())
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(stmt.order_by(BuilderProject.id.desc())
                      .limit(limit).offset(offset)).all()
    return list(rows), total


def update_project(db: Session, tenant_id: int, project_id: int,
                   fields: Dict[str, Any]) -> BuilderProject:
    ensure_schema(db)
    row = get_row(db, BuilderProject, tenant_id, project_id, "project")
    if not fields:
        raise ValidationError("no fields to update")
    if "builder_name" in fields:
        row.builder_name = require_text(fields, "builder_name")
    if "name" in fields:
        row.name = require_text(fields, "name")
    for key, limit in (("city", 120), ("locality", 120), ("rera_id", 80)):
        if key in fields:
            setattr(row, key, opt_text(fields, key, limit))
    if "status" in fields:
        row.status = choice(fields, "status", PROJECT_STATUSES)
    if "possession_date" in fields:
        row.possession_date = opt_date(fields, "possession_date")
    db.flush()
    emit(db, tenant_id, "realestate.project.updated", "project:%d" % row.id,
         {"status": row.status})
    db.commit()
    return row


# ------------------------------------------------------------------- units
def _unit_values(fields: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "unit_code": require_text(fields, "unit_code", 60),
        "tower": opt_text(fields, "tower", 60),
        "floor": opt_int(fields, "floor", minimum=0, maximum=200, default=0),
        "bhk": require_int(fields, "bhk", minimum=1, maximum=20),
        "carpet_sqft": require_int(fields, "carpet_sqft", minimum=1),
        "facing": opt_text(fields, "facing", 30),
        "status": choice(fields, "status", UNIT_STATUSES, "available"),
        "base_price": opt_int(fields, "base_price", minimum=1),
    }


def create_units(db: Session, tenant_id: int, project_id: int,
                 units: List[Dict[str, Any]]) -> List[InventoryUnit]:
    """Bulk-create inventory atomically; any duplicate code rolls back all."""
    ensure_schema(db)
    get_row(db, BuilderProject, tenant_id, project_id, "project")
    if not isinstance(units, list) or not units:
        raise ValidationError("units must be a non-empty list")
    if len(units) > 500:
        raise ValidationError("at most 500 units per batch")
    codes = [clean(u.get("unit_code"), 60) if isinstance(u, dict) else ""
             for u in units]
    if len(set(codes)) != len(codes):
        raise ValidationError("duplicate unit_code in batch")
    rows = []
    for fields in units:
        if not isinstance(fields, dict):
            raise ValidationError("each unit must be an object")
        rows.append(InventoryUnit(tenant_id=tenant_id, project_id=project_id,
                                  **_unit_values(fields)))
    db.add_all(rows)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ValidationError(
            "unit_code already exists in this project") from None
    emit(db, tenant_id, "realestate.units.created", "project:%d" % project_id,
         {"count": len(rows)})
    db.commit()
    return rows


def create_unit(db: Session, tenant_id: int, project_id: int,
                fields: Dict[str, Any]) -> InventoryUnit:
    return create_units(db, tenant_id, project_id, [fields])[0]


def get_unit(db: Session, tenant_id: int, unit_id: int) -> InventoryUnit:
    ensure_schema(db)
    return get_row(db, InventoryUnit, tenant_id, unit_id, "unit")


def list_units(db: Session, tenant_id: int, project_id: int, *,
               status: Optional[str] = None, bhk: Optional[int] = None,
               tower: Optional[str] = None, limit: int = 50,
               offset: int = 0) -> Tuple[List[InventoryUnit], int]:
    ensure_schema(db)
    get_row(db, BuilderProject, tenant_id, project_id, "project")
    limit, offset = page(limit, offset)
    stmt = select(InventoryUnit).where(
        InventoryUnit.tenant_id == tenant_id,
        InventoryUnit.project_id == project_id)
    if status:
        if status not in UNIT_STATUSES:
            raise ValidationError("unknown unit status")
        stmt = stmt.where(InventoryUnit.status == status)
    if bhk is not None:
        stmt = stmt.where(InventoryUnit.bhk == bhk)
    if tower:
        stmt = stmt.where(func.lower(InventoryUnit.tower) == tower.strip().lower())
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(stmt.order_by(InventoryUnit.tower, InventoryUnit.floor,
                                    InventoryUnit.unit_code)
                      .limit(limit).offset(offset)).all()
    return list(rows), total


def set_unit_status(db: Session, tenant_id: int, unit_id: int,
                    status: str) -> InventoryUnit:
    ensure_schema(db)
    row = get_row(db, InventoryUnit, tenant_id, unit_id, "unit")
    target = (status or "").strip().lower()
    if target not in UNIT_STATUSES:
        raise ValidationError("unknown unit status")
    if target == row.status:
        return row  # idempotent
    if target not in UNIT_TRANSITIONS.get(row.status, set()):
        raise ValidationError(
            "unit cannot move %s -> %s" % (row.status, target))
    previous = row.status
    row.status = target
    db.flush()
    emit(db, tenant_id, "realestate.unit.status", "unit:%d" % row.id,
         {"from": previous, "to": target, "unit_code": row.unit_code})
    db.commit()
    return row


def update_unit(db: Session, tenant_id: int, unit_id: int,
                fields: Dict[str, Any]) -> InventoryUnit:
    ensure_schema(db)
    row = get_row(db, InventoryUnit, tenant_id, unit_id, "unit")
    if not fields:
        raise ValidationError("no fields to update")
    if "status" in fields:
        target = choice(fields, "status", UNIT_STATUSES)
        if target != row.status and \
                target not in UNIT_TRANSITIONS.get(row.status, set()):
            raise ValidationError(
                "unit cannot move %s -> %s" % (row.status, target))
        row.status = target
    if "tower" in fields:
        row.tower = opt_text(fields, "tower", 60)
    if "facing" in fields:
        row.facing = opt_text(fields, "facing", 30)
    if "floor" in fields:
        row.floor = opt_int(fields, "floor", minimum=0, maximum=200, default=0)
    if "bhk" in fields:
        row.bhk = require_int(fields, "bhk", minimum=1, maximum=20)
    if "carpet_sqft" in fields:
        row.carpet_sqft = require_int(fields, "carpet_sqft", minimum=1)
    if "base_price" in fields:
        row.base_price = opt_int(fields, "base_price", minimum=1)
    db.flush()
    emit(db, tenant_id, "realestate.unit.updated", "unit:%d" % row.id,
         {"status": row.status})
    db.commit()
    return row


# ------------------------------------------------------------ price sheets
def create_price_sheet(db: Session, tenant_id: int, project_id: int,
                       fields: Dict[str, Any]) -> PriceSheet:
    """New draft version (auto-incremented unless ``version`` is given).

    A draft never changes live quotes; publishing supersedes the
    previously published sheet, so quote history stays reproducible.
    """
    ensure_schema(db)
    get_row(db, BuilderProject, tenant_id, project_id, "project")
    version = opt_int(fields, "version", minimum=1)
    if version is None:
        current = db.scalar(select(func.max(PriceSheet.version)).where(
            PriceSheet.tenant_id == tenant_id,
            PriceSheet.project_id == project_id))
        version = int(current or 0) + 1
    row = PriceSheet(
        tenant_id=tenant_id, project_id=project_id, version=version,
        status="draft",
        effective_from=opt_date(fields, "effective_from"),
        base_rate_per_sqft=require_int(fields, "base_rate_per_sqft", minimum=1),
        floor_rise_per_floor=opt_int(fields, "floor_rise_per_floor", default=0),
        plc_amount=opt_int(fields, "plc_amount", default=0),
        clubhouse_amount=opt_int(fields, "clubhouse_amount", default=0),
        parking_amount=opt_int(fields, "parking_amount", default=0),
        gst_bps=opt_int(fields, "gst_bps", minimum=0, maximum=10000, default=0),
        notes=opt_text(fields, "notes", 1000))
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ValidationError(
            "price sheet version %d already exists" % version) from None
    emit(db, tenant_id, "realestate.price_sheet.created",
         "price_sheet:%d" % row.id, {"project_id": project_id, "version": version})
    db.commit()
    return row


def list_price_sheets(db: Session, tenant_id: int,
                      project_id: int) -> List[PriceSheet]:
    ensure_schema(db)
    get_row(db, BuilderProject, tenant_id, project_id, "project")
    return list(db.scalars(select(PriceSheet).where(
        PriceSheet.tenant_id == tenant_id,
        PriceSheet.project_id == project_id)
        .order_by(PriceSheet.version.desc())).all())


def publish_price_sheet(db: Session, tenant_id: int,
                        sheet_id: int) -> PriceSheet:
    ensure_schema(db)
    row = get_row(db, PriceSheet, tenant_id, sheet_id, "price sheet")
    if row.status == "published":
        return row  # idempotent
    if row.status == "superseded":
        raise ValidationError("a superseded price sheet cannot be republished")
    for other in db.scalars(select(PriceSheet).where(
            PriceSheet.tenant_id == tenant_id,
            PriceSheet.project_id == row.project_id,
            PriceSheet.status == "published")).all():
        other.status = "superseded"
    row.status = "published"
    db.flush()
    emit(db, tenant_id, "realestate.price_sheet.published",
         "price_sheet:%d" % row.id,
         {"project_id": row.project_id, "version": row.version})
    db.commit()
    return row


def _published_sheet(db: Session, tenant_id: int,
                     project_id: int) -> Optional[PriceSheet]:
    return db.scalar(select(PriceSheet).where(
        PriceSheet.tenant_id == tenant_id,
        PriceSheet.project_id == project_id,
        PriceSheet.status == "published")
        .order_by(PriceSheet.version.desc()))


def quote_unit(db: Session, tenant_id: int, unit_id: int,
               sheet_id: Optional[int] = None) -> Dict[str, Any]:
    """Itemised quote: base (override, else carpet*rate + floor-rise
    above ground floor) + PLC/clubhouse/parking + GST on the subtotal."""
    ensure_schema(db)
    unit = get_row(db, InventoryUnit, tenant_id, unit_id, "unit")
    if sheet_id is not None:
        sheet = get_row(db, PriceSheet, tenant_id, sheet_id, "price sheet")
        if sheet.project_id != unit.project_id:
            raise ValidationError("price sheet belongs to another project")
    else:
        sheet = _published_sheet(db, tenant_id, unit.project_id)
        if sheet is None:
            raise ValidationError("no published price sheet for this project")
    if unit.base_price:
        base = unit.base_price
        floor_rise = 0
    else:
        base = unit.carpet_sqft * sheet.base_rate_per_sqft
        floor_rise = max(0, unit.floor - 1) * sheet.floor_rise_per_floor \
            * unit.carpet_sqft
    charges = sheet.plc_amount + sheet.clubhouse_amount + sheet.parking_amount
    subtotal = base + floor_rise + charges
    gst = bps_of(subtotal, sheet.gst_bps)
    return {"unit_id": unit.id, "unit_code": unit.unit_code,
            "project_id": unit.project_id, "price_sheet_id": sheet.id,
            "price_sheet_version": sheet.version,
            "price_sheet_status": sheet.status,
            "carpet_sqft": unit.carpet_sqft, "floor": unit.floor,
            "base_amount": base, "floor_rise_amount": floor_rise,
            "plc_amount": sheet.plc_amount,
            "clubhouse_amount": sheet.clubhouse_amount,
            "parking_amount": sheet.parking_amount,
            "subtotal": subtotal, "gst_bps": sheet.gst_bps,
            "gst_amount": gst, "total": subtotal + gst}


def inventory_summary(db: Session, tenant_id: int,
                      project_id: int) -> Dict[str, Any]:
    ensure_schema(db)
    project = get_row(db, BuilderProject, tenant_id, project_id, "project")
    units = list(db.scalars(select(InventoryUnit).where(
        InventoryUnit.tenant_id == tenant_id,
        InventoryUnit.project_id == project_id)).all())
    counts = {status: 0 for status in UNIT_STATUSES}
    for unit in units:
        counts[unit.status] = counts.get(unit.status, 0) + 1
    available = [u for u in units if u.status == "available"]
    sheet = _published_sheet(db, tenant_id, project_id)
    potential = None
    if sheet is not None:
        potential = sum(quote_unit(db, tenant_id, u.id, sheet.id)["total"]
                        for u in available)
    return {"project_id": project.id, "project_name": project.name,
            "total_units": len(units), "counts": counts,
            "available_carpet_sqft": sum(u.carpet_sqft for u in available),
            "published_price_sheet_version": sheet.version if sheet else None,
            "available_potential_value": potential}
