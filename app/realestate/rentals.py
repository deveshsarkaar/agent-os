"""Rental & property management: leases with a tenant-verification
checklist, rent schedules with escalation/proration, rent reminder
generation, and maintenance tickets with SLA tracking.

Reminders are generated rows only -- nothing is sent from here.
"""
from __future__ import annotations

import calendar
import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..integrations.adapters._portals import normalize_email, normalize_phone
from ..properties import PropertyListing
from . import (
    LEASE_STATUSES, MAINTENANCE_CATEGORIES, MAINTENANCE_PRIORITIES,
    MAINTENANCE_STATUSES, RENT_STATUSES, VERIFICATION_ITEMS,
    VERIFICATION_ITEM_STATUSES, Lease, MaintenanceTicket, RentInvoice,
)
from .common import (
    ValidationError, cancel_pending_reminders, clean, emit, ensure_schema,
    generate_reminders, get_row, iso, opt_date, opt_int, opt_text, page,
    parse_date, parse_datetime, require_int, require_text,
)

LEASE_TRANSITIONS = {
    "draft": {"active", "terminated"},
    "active": {"notice", "ended", "terminated"},
    "notice": {"ended", "terminated", "active"},
    "ended": set(),
    "terminated": set(),
}
MAINTENANCE_TRANSITIONS = {
    "open": {"assigned", "in_progress", "resolved", "cancelled"},
    "assigned": {"in_progress", "resolved", "open", "cancelled"},
    "in_progress": {"resolved", "assigned", "cancelled"},
    "resolved": {"closed", "open"},       # open = reopened
    "closed": {"open"},
    "cancelled": {"open"},
}
SLA_HOURS = {"urgent": 4, "high": 24, "normal": 72, "low": 168}


# ------------------------------------------------------------------- leases
def _verification(row: Lease) -> Dict[str, str]:
    try:
        stored = json.loads(row.verification or "{}")
    except ValueError:
        stored = {}
    return {item: stored.get(item, "pending") for item in VERIFICATION_ITEMS}


def _verification_status(checklist: Dict[str, str]) -> str:
    values = list(checklist.values())
    if any(value == "rejected" for value in values):
        return "rejected"
    if all(value in ("verified", "waived") for value in values):
        return "verified"
    if any(value != "pending" for value in values):
        return "in_progress"
    return "not_started"


def lease_dict(row: Lease) -> Dict[str, Any]:
    return {"id": row.id, "tenant_id": row.tenant_id,
            "property_id": row.property_id, "property_ref": row.property_ref,
            "landlord_name": row.landlord_name, "tenant_name": row.tenant_name,
            "tenant_phone": row.tenant_phone, "tenant_email": row.tenant_email,
            "monthly_rent": row.monthly_rent, "deposit": row.deposit,
            "start_date": row.start_date, "end_date": row.end_date,
            "rent_due_day": row.rent_due_day,
            "escalation_bps": row.escalation_bps, "status": row.status,
            "verification_status": row.verification_status,
            "verification": _verification(row),
            "created_at": iso(row.created_at), "updated_at": iso(row.updated_at)}


def create_lease(db: Session, tenant_id: int,
                 fields: Dict[str, Any]) -> Lease:
    ensure_schema(db)
    property_id = opt_int(fields, "property_id", minimum=1)
    property_ref = opt_text(fields, "property_ref", 200)
    if property_id is not None:
        prop = get_row(db, PropertyListing, tenant_id, property_id, "property")
        property_ref = property_ref or prop.title
    if not property_ref:
        raise ValidationError("property_ref or property_id is required")
    start = parse_date(fields.get("start_date"), "start_date")
    end = parse_date(fields.get("end_date"), "end_date")
    if end <= start:
        raise ValidationError("end_date must be after start_date")
    phone = ""
    if fields.get("tenant_phone"):
        phone = normalize_phone(fields.get("tenant_phone")) or ""
        if not phone:
            raise ValidationError("tenant_phone is not valid")
    email = None
    if fields.get("tenant_email"):
        email = normalize_email(fields.get("tenant_email"))
        if not email:
            raise ValidationError("tenant_email is not valid")
    row = Lease(
        tenant_id=tenant_id, property_id=property_id,
        property_ref=property_ref,
        landlord_name=opt_text(fields, "landlord_name"),
        tenant_name=require_text(fields, "tenant_name"),
        tenant_phone=phone, tenant_email=email,
        monthly_rent=require_int(fields, "monthly_rent", minimum=1),
        deposit=opt_int(fields, "deposit", minimum=0, default=0),
        start_date=start.isoformat(), end_date=end.isoformat(),
        rent_due_day=opt_int(fields, "rent_due_day", minimum=1, maximum=28,
                             default=5),
        escalation_bps=opt_int(fields, "escalation_bps", minimum=0,
                               maximum=10000, default=0),
        status="draft", verification_status="not_started",
        verification=json.dumps({item: "pending"
                                 for item in VERIFICATION_ITEMS}))
    db.add(row)
    db.flush()
    emit(db, tenant_id, "realestate.lease.created", "lease:%d" % row.id,
         {"property_ref": property_ref, "tenant_name": row.tenant_name})
    db.commit()
    return row


def get_lease(db: Session, tenant_id: int, lease_id: int) -> Lease:
    ensure_schema(db)
    return get_row(db, Lease, tenant_id, lease_id, "lease")


def list_leases(db: Session, tenant_id: int, *,
                status: Optional[str] = None,
                verification_status: Optional[str] = None,
                limit: int = 50, offset: int = 0) -> Tuple[List[Lease], int]:
    ensure_schema(db)
    limit, offset = page(limit, offset)
    stmt = select(Lease).where(Lease.tenant_id == tenant_id)
    if status:
        if status not in LEASE_STATUSES:
            raise ValidationError("unknown lease status")
        stmt = stmt.where(Lease.status == status)
    if verification_status:
        stmt = stmt.where(Lease.verification_status == verification_status)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(stmt.order_by(Lease.id.desc())
                      .limit(limit).offset(offset)).all()
    return list(rows), total


def update_verification(db: Session, tenant_id: int, lease_id: int,
                        items: Dict[str, Any]) -> Lease:
    """Patch checklist items; the overall status is derived, never set
    directly: any rejected item rejects, all verified/waived verifies."""
    ensure_schema(db)
    row = get_row(db, Lease, tenant_id, lease_id, "lease")
    if not isinstance(items, dict) or not items:
        raise ValidationError("verification items are required")
    checklist = _verification(row)
    for item, status in items.items():
        if item not in VERIFICATION_ITEMS:
            raise ValidationError("unknown verification item: %s" % item)
        value = clean(status, 20).lower()
        if value not in VERIFICATION_ITEM_STATUSES:
            raise ValidationError("unknown verification item status")
        checklist[item] = value
    row.verification = json.dumps(checklist)
    row.verification_status = _verification_status(checklist)
    db.flush()
    emit(db, tenant_id, "realestate.lease.verification",
         "lease:%d" % row.id, {"verification_status": row.verification_status})
    db.commit()
    return row


def set_lease_status(db: Session, tenant_id: int, lease_id: int,
                     status: str) -> Lease:
    """Activation is gated on a verified tenant checklist."""
    ensure_schema(db)
    row = get_row(db, Lease, tenant_id, lease_id, "lease")
    target = (status or "").strip().lower()
    if target not in LEASE_STATUSES:
        raise ValidationError("unknown lease status")
    if target == row.status:
        return row
    if target not in LEASE_TRANSITIONS.get(row.status, set()):
        raise ValidationError(
            "lease cannot move %s -> %s" % (row.status, target))
    if target == "active" and row.verification_status != "verified":
        raise ValidationError(
            "tenant verification must be verified before activation "
            "(currently %s)" % row.verification_status)
    previous = row.status
    row.status = target
    db.flush()
    emit(db, tenant_id, "realestate.lease.status", "lease:%d" % row.id,
         {"from": previous, "to": target})
    db.commit()
    return row


# ---------------------------------------------------------------- rent dues
def rent_dict(row: RentInvoice, today: Optional[date] = None) -> Dict[str, Any]:
    today = today or datetime.now(timezone.utc).date()
    return {"id": row.id, "tenant_id": row.tenant_id, "lease_id": row.lease_id,
            "period": row.period, "due_date": row.due_date,
            "amount": row.amount, "paid_amount": row.paid_amount,
            "balance": row.amount - row.paid_amount,
            "paid_date": row.paid_date, "status": row.status,
            "is_overdue": bool(row.status in ("scheduled", "due", "partial",
                                              "overdue")
                               and parse_date(row.due_date) < today
                               and row.paid_amount < row.amount),
            "created_at": iso(row.created_at), "updated_at": iso(row.updated_at)}


def _escalated_rent(monthly_rent: int, escalation_bps: int, years: int) -> int:
    if years <= 0 or not escalation_bps:
        return monthly_rent
    numerator = monthly_rent * (10000 + escalation_bps) ** years
    denominator = 10000 ** years
    return (numerator + denominator // 2) // denominator


def generate_rent_schedule(db: Session, tenant_id: int,
                           lease_id: int) -> List[RentInvoice]:
    """One invoice per calendar month of the lease (max 120), prorated
    for partial first/last months, escalated on each lease anniversary.
    Idempotent: an existing period is never rewritten, so regenerating
    after a rent change cannot rewrite history."""
    ensure_schema(db)
    lease = get_row(db, Lease, tenant_id, lease_id, "lease")
    start = parse_date(lease.start_date)
    end = parse_date(lease.end_date)
    existing = {row.period for row in db.scalars(select(RentInvoice).where(
        RentInvoice.tenant_id == tenant_id,
        RentInvoice.lease_id == lease.id)).all()}
    created: List[RentInvoice] = []
    year, month = start.year, start.month
    for _ in range(120):
        period_start = date(year, month, 1)
        if period_start > end:
            break
        days_in_month = calendar.monthrange(year, month)[1]
        period_end = date(year, month, days_in_month)
        covered_from = max(start, period_start)
        covered_to = min(end, period_end)
        covered_days = (covered_to - covered_from).days + 1
        years = year - start.year - (1 if month < start.month else 0)
        rent = _escalated_rent(lease.monthly_rent, lease.escalation_bps, years)
        if covered_days >= days_in_month:
            amount = rent
        else:
            amount = (rent * covered_days + days_in_month // 2) // days_in_month
        period = "%04d-%02d" % (year, month)
        if period not in existing and amount > 0:
            due_day = min(lease.rent_due_day, days_in_month)
            due = date(year, month, due_day)
            if due < covered_from:
                due = covered_from
            row = RentInvoice(tenant_id=tenant_id, lease_id=lease.id,
                              period=period, due_date=due.isoformat(),
                              amount=amount, status="scheduled")
            db.add(row)
            created.append(row)
        month += 1
        if month > 12:
            month, year = 1, year + 1
    db.flush()
    emit(db, tenant_id, "realestate.rent.schedule", "lease:%d" % lease.id,
         {"created": len(created)})
    db.commit()
    return created


def list_rent_invoices(db: Session, tenant_id: int, lease_id: int, *,
                       status: Optional[str] = None, limit: int = 100,
                       offset: int = 0) -> List[RentInvoice]:
    ensure_schema(db)
    get_row(db, Lease, tenant_id, lease_id, "lease")
    limit, offset = page(limit, offset)
    stmt = select(RentInvoice).where(RentInvoice.tenant_id == tenant_id,
                                     RentInvoice.lease_id == lease_id)
    if status:
        if status not in RENT_STATUSES:
            raise ValidationError("unknown rent status")
        stmt = stmt.where(RentInvoice.status == status)
    return list(db.scalars(stmt.order_by(RentInvoice.period)
                           .limit(limit).offset(offset)).all())


def refresh_rent_statuses(db: Session, tenant_id: int, lease_id: int,
                          as_of: Optional[date] = None) -> List[RentInvoice]:
    """scheduled -> due (within 7 days) -> overdue, as of a date.
    Paid/partial/waived rows are left alone (partial overdue-ness is
    reported via ``is_overdue``)."""
    ensure_schema(db)
    get_row(db, Lease, tenant_id, lease_id, "lease")
    as_of = as_of or datetime.now(timezone.utc).date()
    rows = list(db.scalars(select(RentInvoice).where(
        RentInvoice.tenant_id == tenant_id,
        RentInvoice.lease_id == lease_id)).all())
    for row in rows:
        if row.status not in ("scheduled", "due", "overdue"):
            continue
        due = parse_date(row.due_date)
        if due < as_of:
            row.status = "overdue"
        elif due <= as_of + timedelta(days=7):
            row.status = "due"
        else:
            row.status = "scheduled"
    db.flush()
    db.commit()
    return rows


def pay_rent(db: Session, tenant_id: int, invoice_id: int,
             fields: Dict[str, Any]) -> RentInvoice:
    ensure_schema(db)
    row = get_row(db, RentInvoice, tenant_id, invoice_id, "rent invoice")
    if row.status in ("paid", "waived"):
        raise ValidationError("rent invoice is already %s" % row.status)
    amount = require_int(fields, "amount", minimum=1)
    if row.paid_amount + amount > row.amount:
        raise ValidationError("payment exceeds the outstanding balance")
    row.paid_amount += amount
    row.paid_date = opt_date(fields, "paid_date") or \
        datetime.now(timezone.utc).date().isoformat()
    row.status = "paid" if row.paid_amount >= row.amount else "partial"
    db.flush()
    if row.status == "paid":
        cancel_pending_reminders(db, tenant_id, "rent", row.id)
    emit(db, tenant_id, "realestate.rent.paid", "rent_invoice:%d" % row.id,
         {"amount": amount, "status": row.status})
    db.commit()
    return row


def waive_rent(db: Session, tenant_id: int, invoice_id: int) -> RentInvoice:
    ensure_schema(db)
    row = get_row(db, RentInvoice, tenant_id, invoice_id, "rent invoice")
    if row.status == "paid":
        raise ValidationError("a paid rent invoice cannot be waived")
    if row.status != "waived":
        row.status = "waived"
        db.flush()
        cancel_pending_reminders(db, tenant_id, "rent", row.id)
        emit(db, tenant_id, "realestate.rent.waived",
             "rent_invoice:%d" % row.id, {})
        db.commit()
    return row


def generate_rent_reminders(db: Session, tenant_id: int, invoice_id: int,
                            offsets: Optional[List[int]] = None,
                            today: Optional[date] = None) -> List[Any]:
    """Reminder schedule for one rent invoice (generation only)."""
    ensure_schema(db)
    row = get_row(db, RentInvoice, tenant_id, invoice_id, "rent invoice")
    if row.status in ("paid", "waived"):
        cancel_pending_reminders(db, tenant_id, "rent", row.id)
        db.commit()
        return []
    lease = db.scalar(select(Lease).where(Lease.id == row.lease_id,
                                          Lease.tenant_id == tenant_id))
    recipient = lease.tenant_name if lease else "lease:%d" % row.lease_id
    balance = row.amount - row.paid_amount
    created = generate_reminders(
        db, tenant_id, kind="rent", entity_id=row.id, due_date=row.due_date,
        recipient_ref=recipient,
        message="Rent of Rs %d for %s (%s) is due on %s."
                % (balance, lease.property_ref if lease else "",
                   row.period, row.due_date),
        offsets=offsets, today=today)
    emit(db, tenant_id, "realestate.rent.reminders",
         "rent_invoice:%d" % row.id, {"created": len(created)})
    db.commit()
    return created


def rent_summary(db: Session, tenant_id: int, lease_id: int,
                 today: Optional[date] = None) -> Dict[str, Any]:
    ensure_schema(db)
    get_row(db, Lease, tenant_id, lease_id, "lease")
    today = today or datetime.now(timezone.utc).date()
    rows = list(db.scalars(select(RentInvoice).where(
        RentInvoice.tenant_id == tenant_id,
        RentInvoice.lease_id == lease_id)).all())
    return {"lease_id": lease_id, "invoices": len(rows),
            "total_amount": sum(row.amount for row in rows),
            "collected": sum(row.paid_amount for row in rows),
            "outstanding": sum(row.amount - row.paid_amount for row in rows
                               if row.status != "waived"),
            "overdue_count": sum(1 for row in rows
                                 if rent_dict(row, today)["is_overdue"]),
            "overdue_amount": sum(row.amount - row.paid_amount for row in rows
                                  if rent_dict(row, today)["is_overdue"])}


# -------------------------------------------------------------- maintenance
def ticket_dict(row: MaintenanceTicket,
                now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    due = row.sla_due_at
    if due is not None and due.tzinfo is None:
        due = due.replace(tzinfo=timezone.utc)
    breached = bool(due and row.status not in ("resolved", "closed", "cancelled")
                    and due < now)
    resolved_late = bool(due and row.resolved_at and
                         (row.resolved_at.replace(tzinfo=timezone.utc)
                          if row.resolved_at.tzinfo is None
                          else row.resolved_at) > due)
    return {"id": row.id, "tenant_id": row.tenant_id, "lease_id": row.lease_id,
            "property_ref": row.property_ref, "title": row.title,
            "description": row.description, "category": row.category,
            "priority": row.priority, "status": row.status,
            "reported_by": row.reported_by, "assignee": row.assignee,
            "sla_hours": row.sla_hours, "sla_due_at": iso(row.sla_due_at),
            "sla_breached": breached, "resolved_late": resolved_late,
            "resolved_at": iso(row.resolved_at),
            "resolution_note": row.resolution_note,
            "cost_amount": row.cost_amount,
            "created_at": iso(row.created_at), "updated_at": iso(row.updated_at)}


def create_ticket(db: Session, tenant_id: int,
                  fields: Dict[str, Any]) -> MaintenanceTicket:
    ensure_schema(db)
    lease_id = opt_int(fields, "lease_id", minimum=1)
    property_ref = opt_text(fields, "property_ref", 200)
    if lease_id is not None:
        lease = get_row(db, Lease, tenant_id, lease_id, "lease")
        property_ref = property_ref or lease.property_ref
    category = clean(fields.get("category"), 30).lower() or "other"
    if category not in MAINTENANCE_CATEGORIES:
        raise ValidationError("unknown maintenance category")
    priority = clean(fields.get("priority"), 20).lower() or "normal"
    if priority not in MAINTENANCE_PRIORITIES:
        raise ValidationError("unknown maintenance priority")
    sla_hours = opt_int(fields, "sla_hours", minimum=1, maximum=24 * 30,
                        default=SLA_HOURS[priority])
    reported_at = parse_datetime(fields["reported_at"], "reported_at") \
        if fields.get("reported_at") else datetime.now(timezone.utc)
    row = MaintenanceTicket(
        tenant_id=tenant_id, lease_id=lease_id, property_ref=property_ref,
        title=require_text(fields, "title"),
        description=opt_text(fields, "description", 2000),
        category=category, priority=priority, status="open",
        reported_by=opt_text(fields, "reported_by"),
        assignee=opt_text(fields, "assignee"), sla_hours=sla_hours,
        sla_due_at=reported_at + timedelta(hours=sla_hours))
    db.add(row)
    db.flush()
    emit(db, tenant_id, "realestate.maintenance.created",
         "ticket:%d" % row.id, {"priority": priority, "category": category})
    db.commit()
    return row


def get_ticket(db: Session, tenant_id: int, ticket_id: int) -> MaintenanceTicket:
    ensure_schema(db)
    return get_row(db, MaintenanceTicket, tenant_id, ticket_id, "ticket")


def list_tickets(db: Session, tenant_id: int, *,
                 status: Optional[str] = None,
                 priority: Optional[str] = None,
                 lease_id: Optional[int] = None,
                 breached_only: bool = False,
                 now: Optional[datetime] = None,
                 limit: int = 50, offset: int = 0
                 ) -> Tuple[List[MaintenanceTicket], int]:
    ensure_schema(db)
    limit, offset = page(limit, offset)
    now = now or datetime.now(timezone.utc)
    stmt = select(MaintenanceTicket).where(
        MaintenanceTicket.tenant_id == tenant_id)
    if status:
        if status not in MAINTENANCE_STATUSES:
            raise ValidationError("unknown ticket status")
        stmt = stmt.where(MaintenanceTicket.status == status)
    if priority:
        if priority not in MAINTENANCE_PRIORITIES:
            raise ValidationError("unknown ticket priority")
        stmt = stmt.where(MaintenanceTicket.priority == priority)
    if lease_id is not None:
        stmt = stmt.where(MaintenanceTicket.lease_id == lease_id)
    if breached_only:
        stmt = stmt.where(
            MaintenanceTicket.status.not_in(("resolved", "closed", "cancelled")),
            MaintenanceTicket.sla_due_at.is_not(None),
            MaintenanceTicket.sla_due_at < now.replace(tzinfo=None))
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(stmt.order_by(MaintenanceTicket.sla_due_at,
                                    MaintenanceTicket.id.desc())
                      .limit(limit).offset(offset)).all()
    return list(rows), total


def update_ticket(db: Session, tenant_id: int, ticket_id: int,
                  fields: Dict[str, Any]) -> MaintenanceTicket:
    """Status/assignee/cost patch with transition rules.  Resolving
    stamps resolved_at; reopening clears it and restarts the SLA clock."""
    ensure_schema(db)
    row = get_row(db, MaintenanceTicket, tenant_id, ticket_id, "ticket")
    if not fields:
        raise ValidationError("no fields to update")
    now = parse_datetime(fields["now"], "now") if fields.get("now") \
        else datetime.now(timezone.utc)
    if "assignee" in fields:
        row.assignee = opt_text(fields, "assignee")
        if row.assignee and row.status == "open" and "status" not in fields:
            row.status = "assigned"
    if "priority" in fields:
        priority = clean(fields.get("priority"), 20).lower()
        if priority not in MAINTENANCE_PRIORITIES:
            raise ValidationError("unknown ticket priority")
        row.priority = priority
    if "cost_amount" in fields:
        row.cost_amount = opt_int(fields, "cost_amount", minimum=0)
    if "resolution_note" in fields:
        row.resolution_note = opt_text(fields, "resolution_note", 2000)
    if "status" in fields:
        target = clean(fields.get("status"), 20).lower()
        if target not in MAINTENANCE_STATUSES:
            raise ValidationError("unknown ticket status")
        if target != row.status:
            if target not in MAINTENANCE_TRANSITIONS.get(row.status, set()):
                raise ValidationError(
                    "ticket cannot move %s -> %s" % (row.status, target))
            if target == "resolved":
                row.resolved_at = now
            if target == "open" and row.status in ("resolved", "closed",
                                                   "cancelled"):
                row.resolved_at = None
                row.sla_due_at = now + timedelta(hours=row.sla_hours)
            row.status = target
    db.flush()
    emit(db, tenant_id, "realestate.maintenance.updated",
         "ticket:%d" % row.id, {"status": row.status})
    db.commit()
    return row
