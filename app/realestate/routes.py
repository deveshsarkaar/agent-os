"""HTTP surface for the real-estate deep flows, under /api/realestate.

Authenticated and tenant-scoped throughout (another tenant's id is a
404).  Bodies are plain objects validated by the service layer, which
answers 422 with the domain reason.  Reminder/reply endpoints only
generate and list queue rows -- nothing is sent from here.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..ops.flow_observability import flow_name, observed_flow
from ..security import current_user, resolve_tenant
from . import builder, journeys, nri, partners, portal_intake, rentals
from .common import RealEstateError, list_reminders, reminder_dict, \
    set_reminder_status

router = APIRouter(prefix="/api/realestate", tags=["realestate"])


def _call(fn, *args, **kwargs):
    # Every real-estate flow run is logged + metered, and a failure
    # queues a flow_failure alert (app.ops.flow_observability). The
    # domain error still answers with its own status/detail.
    try:
        with observed_flow(flow_name(fn)):
            return fn(*args, **kwargs)
    except RealEstateError as exc:
        raise HTTPException(status_code=exc.status_code,
                            detail=str(exc)) from None


def _tenant(user: User, db: Session, header: str) -> int:
    return resolve_tenant(user, db, header)


# ------------------------------------------------------------------ builder
@router.post("/projects", status_code=201)
def create_project(body: Dict[str, Any], user: User = Depends(current_user),
                   x_tenant_id: str = Header(default=""),
                   db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return builder.project_dict(_call(builder.create_project, db, tenant_id, body))


@router.get("/projects")
def list_projects(status: Optional[str] = Query(default=None),
                  city: Optional[str] = Query(default=None),
                  limit: int = Query(default=50, ge=1, le=100),
                  offset: int = Query(default=0, ge=0),
                  user: User = Depends(current_user),
                  x_tenant_id: str = Header(default=""),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    rows, total = _call(builder.list_projects, db, tenant_id, status=status,
                        city=city, limit=limit, offset=offset)
    return {"projects": [builder.project_dict(r) for r in rows],
            "total": total, "limit": limit, "offset": offset}


@router.get("/projects/{project_id}")
def get_project(project_id: int, user: User = Depends(current_user),
                x_tenant_id: str = Header(default=""),
                db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return builder.project_dict(_call(builder.get_project, db, tenant_id,
                                      project_id))


@router.patch("/projects/{project_id}")
def update_project(project_id: int, body: Dict[str, Any],
                   user: User = Depends(current_user),
                   x_tenant_id: str = Header(default=""),
                   db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return builder.project_dict(_call(builder.update_project, db, tenant_id,
                                      project_id, body))


@router.get("/projects/{project_id}/summary")
def project_summary(project_id: int, user: User = Depends(current_user),
                    x_tenant_id: str = Header(default=""),
                    db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(builder.inventory_summary, db, tenant_id, project_id)


@router.post("/projects/{project_id}/units", status_code=201)
def create_units(project_id: int, body: Dict[str, Any],
                 user: User = Depends(current_user),
                 x_tenant_id: str = Header(default=""),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    """One unit object, or {"units": [...]} for an atomic bulk load."""
    tenant_id = _tenant(user, db, x_tenant_id)
    units = body.get("units") if isinstance(body.get("units"), list) else [body]
    rows = _call(builder.create_units, db, tenant_id, project_id, units)
    return {"units": [builder.unit_dict(r) for r in rows], "total": len(rows)}


@router.get("/projects/{project_id}/units")
def list_units(project_id: int, status: Optional[str] = Query(default=None),
               bhk: Optional[int] = Query(default=None, ge=1),
               tower: Optional[str] = Query(default=None),
               limit: int = Query(default=50, ge=1, le=100),
               offset: int = Query(default=0, ge=0),
               user: User = Depends(current_user),
               x_tenant_id: str = Header(default=""),
               db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    rows, total = _call(builder.list_units, db, tenant_id, project_id,
                        status=status, bhk=bhk, tower=tower,
                        limit=limit, offset=offset)
    return {"units": [builder.unit_dict(r) for r in rows], "total": total,
            "limit": limit, "offset": offset}


@router.patch("/units/{unit_id}")
def update_unit(unit_id: int, body: Dict[str, Any],
                user: User = Depends(current_user),
                x_tenant_id: str = Header(default=""),
                db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return builder.unit_dict(_call(builder.update_unit, db, tenant_id,
                                   unit_id, body))


@router.post("/units/{unit_id}/status")
def set_unit_status(unit_id: int, body: Dict[str, Any],
                    user: User = Depends(current_user),
                    x_tenant_id: str = Header(default=""),
                    db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return builder.unit_dict(_call(builder.set_unit_status, db, tenant_id,
                                   unit_id, body.get("status", "")))


@router.get("/units/{unit_id}/quote")
def quote_unit(unit_id: int,
               price_sheet_id: Optional[int] = Query(default=None),
               user: User = Depends(current_user),
               x_tenant_id: str = Header(default=""),
               db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(builder.quote_unit, db, tenant_id, unit_id, price_sheet_id)


@router.post("/projects/{project_id}/price-sheets", status_code=201)
def create_price_sheet(project_id: int, body: Dict[str, Any],
                       user: User = Depends(current_user),
                       x_tenant_id: str = Header(default=""),
                       db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return builder.price_sheet_dict(_call(
        builder.create_price_sheet, db, tenant_id, project_id, body))


@router.get("/projects/{project_id}/price-sheets")
def list_price_sheets(project_id: int, user: User = Depends(current_user),
                      x_tenant_id: str = Header(default=""),
                      db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    rows = _call(builder.list_price_sheets, db, tenant_id, project_id)
    return {"price_sheets": [builder.price_sheet_dict(r) for r in rows]}


@router.post("/price-sheets/{sheet_id}/publish")
def publish_price_sheet(sheet_id: int, user: User = Depends(current_user),
                        x_tenant_id: str = Header(default=""),
                        db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return builder.price_sheet_dict(_call(
        builder.publish_price_sheet, db, tenant_id, sheet_id))


# ----------------------------------------------------------------- partners
@router.post("/partners", status_code=201)
def create_partner(body: Dict[str, Any], user: User = Depends(current_user),
                   x_tenant_id: str = Header(default=""),
                   db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return partners.partner_dict(_call(partners.create_partner, db, tenant_id,
                                       body))


@router.get("/partners")
def list_partners(status: Optional[str] = Query(default=None),
                  city: Optional[str] = Query(default=None),
                  limit: int = Query(default=50, ge=1, le=100),
                  offset: int = Query(default=0, ge=0),
                  user: User = Depends(current_user),
                  x_tenant_id: str = Header(default=""),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    rows, total = _call(partners.list_partners, db, tenant_id, status=status,
                        city=city, limit=limit, offset=offset)
    return {"partners": [partners.partner_dict(r) for r in rows],
            "total": total, "limit": limit, "offset": offset}


@router.get("/partners/{partner_id}")
def get_partner(partner_id: int, user: User = Depends(current_user),
                x_tenant_id: str = Header(default=""),
                db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return partners.partner_dict(_call(partners.get_partner, db, tenant_id,
                                       partner_id))


@router.patch("/partners/{partner_id}")
def update_partner(partner_id: int, body: Dict[str, Any],
                   user: User = Depends(current_user),
                   x_tenant_id: str = Header(default=""),
                   db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return partners.partner_dict(_call(partners.update_partner, db, tenant_id,
                                       partner_id, body))


@router.post("/partners/{partner_id}/{action}")
def partner_action(partner_id: int, action: str, body: Dict[str, Any] = None,
                   user: User = Depends(current_user),
                   x_tenant_id: str = Header(default=""),
                   db: Session = Depends(get_db)) -> Dict[str, Any]:
    """action: approve | reject | suspend | reinstate."""
    tenant_id = _tenant(user, db, x_tenant_id)
    row = _call(partners.set_partner_status, db, tenant_id, partner_id,
                action, (body or {}).get("reason", ""))
    return partners.partner_dict(row)


@router.post("/lead-distribution", status_code=201)
def distribute_lead(body: Dict[str, Any], user: User = Depends(current_user),
                    x_tenant_id: str = Header(default=""),
                    db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return partners.assignment_dict(_call(partners.distribute_lead, db,
                                          tenant_id, body))


@router.post("/lead-distribution/{assignment_id}/reassign", status_code=201)
def reassign_lead(assignment_id: int, body: Dict[str, Any],
                  user: User = Depends(current_user),
                  x_tenant_id: str = Header(default=""),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    row = _call(partners.reassign_lead, db, tenant_id, assignment_id,
                body.get("partner_id"), body.get("reason", ""))
    return partners.assignment_dict(row)


@router.get("/lead-assignments")
def list_assignments(partner_id: Optional[int] = Query(default=None),
                     limit: int = Query(default=50, ge=1, le=100),
                     offset: int = Query(default=0, ge=0),
                     user: User = Depends(current_user),
                     x_tenant_id: str = Header(default=""),
                     db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    rows = _call(partners.list_assignments, db, tenant_id,
                 partner_id=partner_id, limit=limit, offset=offset)
    return {"assignments": [partners.assignment_dict(r) for r in rows]}


# --------------------------------------------------------------- commissions
@router.post("/commissions", status_code=201)
def create_commission(body: Dict[str, Any],
                      user: User = Depends(current_user),
                      x_tenant_id: str = Header(default=""),
                      db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return partners.commission_dict(_call(partners.create_commission, db,
                                          tenant_id, body))


@router.get("/commissions")
def list_commissions(partner_id: Optional[int] = Query(default=None),
                     status: Optional[str] = Query(default=None),
                     overdue_only: bool = Query(default=False),
                     limit: int = Query(default=50, ge=1, le=100),
                     offset: int = Query(default=0, ge=0),
                     user: User = Depends(current_user),
                     x_tenant_id: str = Header(default=""),
                     db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    rows, total = _call(partners.list_commissions, db, tenant_id,
                        partner_id=partner_id, status=status,
                        overdue_only=overdue_only, limit=limit, offset=offset)
    return {"commissions": [partners.commission_dict(r) for r in rows],
            "total": total, "limit": limit, "offset": offset}


@router.get("/commissions/summary")
def commission_summary(partner_id: Optional[int] = Query(default=None),
                       user: User = Depends(current_user),
                       x_tenant_id: str = Header(default=""),
                       db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(partners.commission_summary, db, tenant_id, partner_id)


@router.post("/commissions/{commission_id}/status")
def set_commission_status(commission_id: int, body: Dict[str, Any],
                          user: User = Depends(current_user),
                          x_tenant_id: str = Header(default=""),
                          db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    row = _call(partners.set_commission_status, db, tenant_id, commission_id,
                body.get("status", ""), body)
    return partners.commission_dict(row)


@router.post("/commissions/{commission_id}/reminders", status_code=201)
def commission_reminders(commission_id: int, body: Dict[str, Any] = None,
                         user: User = Depends(current_user),
                         x_tenant_id: str = Header(default=""),
                         db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    rows = _call(partners.generate_commission_reminders, db, tenant_id,
                 commission_id, (body or {}).get("offsets"))
    return {"reminders": [reminder_dict(r) for r in rows],
            "created": len(rows)}


@router.get("/reminders")
def reminders(kind: Optional[str] = Query(default=None),
              status: Optional[str] = Query(default=None),
              due_by: Optional[str] = Query(default=None),
              limit: int = Query(default=50, ge=1, le=100),
              offset: int = Query(default=0, ge=0),
              user: User = Depends(current_user),
              x_tenant_id: str = Header(default=""),
              db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    rows = _call(list_reminders, db, tenant_id, kind=kind, status=status,
                 due_by=due_by, limit=limit, offset=offset)
    return {"reminders": [reminder_dict(r) for r in rows]}


@router.post("/reminders/{reminder_id}/status")
def reminder_status(reminder_id: int, body: Dict[str, Any],
                    user: User = Depends(current_user),
                    x_tenant_id: str = Header(default=""),
                    db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    row = _call(set_reminder_status, db, tenant_id, reminder_id,
                body.get("status", ""))
    return reminder_dict(row)


# ------------------------------------------------------------------- leases
@router.post("/leases", status_code=201)
def create_lease(body: Dict[str, Any], user: User = Depends(current_user),
                 x_tenant_id: str = Header(default=""),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return rentals.lease_dict(_call(rentals.create_lease, db, tenant_id, body))


@router.get("/leases")
def list_leases(status: Optional[str] = Query(default=None),
                verification_status: Optional[str] = Query(default=None),
                limit: int = Query(default=50, ge=1, le=100),
                offset: int = Query(default=0, ge=0),
                user: User = Depends(current_user),
                x_tenant_id: str = Header(default=""),
                db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    rows, total = _call(rentals.list_leases, db, tenant_id, status=status,
                        verification_status=verification_status,
                        limit=limit, offset=offset)
    return {"leases": [rentals.lease_dict(r) for r in rows], "total": total,
            "limit": limit, "offset": offset}


@router.get("/leases/{lease_id}")
def get_lease(lease_id: int, user: User = Depends(current_user),
              x_tenant_id: str = Header(default=""),
              db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return rentals.lease_dict(_call(rentals.get_lease, db, tenant_id, lease_id))


@router.post("/leases/{lease_id}/verification")
def update_verification(lease_id: int, body: Dict[str, Any],
                        user: User = Depends(current_user),
                        x_tenant_id: str = Header(default=""),
                        db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    items = body.get("items") if isinstance(body.get("items"), dict) else body
    return rentals.lease_dict(_call(rentals.update_verification, db,
                                    tenant_id, lease_id, items))


@router.post("/leases/{lease_id}/status")
def set_lease_status(lease_id: int, body: Dict[str, Any],
                     user: User = Depends(current_user),
                     x_tenant_id: str = Header(default=""),
                     db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return rentals.lease_dict(_call(rentals.set_lease_status, db, tenant_id,
                                    lease_id, body.get("status", "")))


@router.post("/leases/{lease_id}/rent-schedule", status_code=201)
def rent_schedule(lease_id: int, user: User = Depends(current_user),
                  x_tenant_id: str = Header(default=""),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    rows = _call(rentals.generate_rent_schedule, db, tenant_id, lease_id)
    return {"invoices": [rentals.rent_dict(r) for r in rows],
            "created": len(rows)}


@router.get("/leases/{lease_id}/rent")
def list_rent(lease_id: int, status: Optional[str] = Query(default=None),
              limit: int = Query(default=100, ge=1, le=100),
              offset: int = Query(default=0, ge=0),
              user: User = Depends(current_user),
              x_tenant_id: str = Header(default=""),
              db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    rows = _call(rentals.list_rent_invoices, db, tenant_id, lease_id,
                 status=status, limit=limit, offset=offset)
    return {"invoices": [rentals.rent_dict(r) for r in rows]}


@router.get("/leases/{lease_id}/rent-summary")
def rent_summary(lease_id: int, user: User = Depends(current_user),
                 x_tenant_id: str = Header(default=""),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(rentals.rent_summary, db, tenant_id, lease_id)


@router.post("/leases/{lease_id}/rent-refresh")
def rent_refresh(lease_id: int, body: Dict[str, Any] = None,
                 user: User = Depends(current_user),
                 x_tenant_id: str = Header(default=""),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    as_of = None
    if body and body.get("as_of"):
        from .common import parse_date
        as_of = _call(parse_date, body["as_of"], "as_of")
    rows = _call(rentals.refresh_rent_statuses, db, tenant_id, lease_id, as_of)
    return {"invoices": [rentals.rent_dict(r, as_of) for r in rows]}


@router.post("/rent/{invoice_id}/pay")
def pay_rent(invoice_id: int, body: Dict[str, Any],
             user: User = Depends(current_user),
             x_tenant_id: str = Header(default=""),
             db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return rentals.rent_dict(_call(rentals.pay_rent, db, tenant_id,
                                   invoice_id, body))


@router.post("/rent/{invoice_id}/waive")
def waive_rent(invoice_id: int, user: User = Depends(current_user),
               x_tenant_id: str = Header(default=""),
               db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return rentals.rent_dict(_call(rentals.waive_rent, db, tenant_id,
                                   invoice_id))


@router.post("/rent/{invoice_id}/reminders", status_code=201)
def rent_reminders(invoice_id: int, body: Dict[str, Any] = None,
                   user: User = Depends(current_user),
                   x_tenant_id: str = Header(default=""),
                   db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    rows = _call(rentals.generate_rent_reminders, db, tenant_id, invoice_id,
                 (body or {}).get("offsets"))
    return {"reminders": [reminder_dict(r) for r in rows],
            "created": len(rows)}


# -------------------------------------------------------------- maintenance
@router.post("/maintenance", status_code=201)
def create_ticket(body: Dict[str, Any], user: User = Depends(current_user),
                  x_tenant_id: str = Header(default=""),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return rentals.ticket_dict(_call(rentals.create_ticket, db, tenant_id,
                                     body))


@router.get("/maintenance")
def list_tickets(status: Optional[str] = Query(default=None),
                 priority: Optional[str] = Query(default=None),
                 lease_id: Optional[int] = Query(default=None),
                 breached_only: bool = Query(default=False),
                 limit: int = Query(default=50, ge=1, le=100),
                 offset: int = Query(default=0, ge=0),
                 user: User = Depends(current_user),
                 x_tenant_id: str = Header(default=""),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    rows, total = _call(rentals.list_tickets, db, tenant_id, status=status,
                        priority=priority, lease_id=lease_id,
                        breached_only=breached_only, limit=limit,
                        offset=offset)
    return {"tickets": [rentals.ticket_dict(r) for r in rows],
            "total": total, "limit": limit, "offset": offset}


@router.get("/maintenance/{ticket_id}")
def get_ticket(ticket_id: int, user: User = Depends(current_user),
               x_tenant_id: str = Header(default=""),
               db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return rentals.ticket_dict(_call(rentals.get_ticket, db, tenant_id,
                                     ticket_id))


@router.patch("/maintenance/{ticket_id}")
def update_ticket(ticket_id: int, body: Dict[str, Any],
                  user: User = Depends(current_user),
                  x_tenant_id: str = Header(default=""),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return rentals.ticket_dict(_call(rentals.update_ticket, db, tenant_id,
                                     ticket_id, body))


# ---------------------------------------------------------------------- NRI
@router.post("/nri/reply-window")
def reply_window(body: Dict[str, Any], user: User = Depends(current_user),
                 x_tenant_id: str = Header(default=""),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    _tenant(user, db, x_tenant_id)
    return _call(nri.reply_window, body)


@router.post("/nri/replies", status_code=201)
def queue_reply(body: Dict[str, Any], user: User = Depends(current_user),
                x_tenant_id: str = Header(default=""),
                db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return nri.reply_dict(_call(nri.queue_reply, db, tenant_id, body))


@router.get("/nri/replies")
def list_replies(status: Optional[str] = Query(default=None),
                 due_by: Optional[str] = Query(default=None),
                 limit: int = Query(default=50, ge=1, le=100),
                 offset: int = Query(default=0, ge=0),
                 user: User = Depends(current_user),
                 x_tenant_id: str = Header(default=""),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    rows = _call(nri.list_replies, db, tenant_id, status=status,
                 due_by=due_by, limit=limit, offset=offset)
    return {"replies": [nri.reply_dict(r) for r in rows]}


@router.post("/nri/replies/mark-due-ready")
def mark_due_ready(body: Dict[str, Any] = None,
                   user: User = Depends(current_user),
                   x_tenant_id: str = Header(default=""),
                   db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    as_of = None
    if body and body.get("as_of"):
        from .common import parse_datetime
        as_of = _call(parse_datetime, body["as_of"], "as_of")
    return {"ready": _call(nri.mark_due_replies_ready, db, tenant_id, as_of)}


@router.post("/nri/replies/{reply_id}/status")
def set_reply_status(reply_id: int, body: Dict[str, Any],
                     user: User = Depends(current_user),
                     x_tenant_id: str = Header(default=""),
                     db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return nri.reply_dict(_call(nri.set_reply_status, db, tenant_id,
                                reply_id, body.get("status", "")))


# ------------------------------------------------------------- portal intake
@router.post("/portal-leads/{portal}/webhook", status_code=201)
def portal_webhook(portal: str, body: Dict[str, Any],
                   user: User = Depends(current_user),
                   x_tenant_id: str = Header(default=""),
                   db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    row, duplicate = _call(portal_intake.ingest_webhook, db, tenant_id,
                           portal, body)
    return {"portal_lead": portal_intake.portal_lead_dict(row),
            "duplicate": duplicate}


@router.post("/portal-leads/{portal}/email", status_code=201)
def portal_email(portal: str, body: Dict[str, Any],
                 user: User = Depends(current_user),
                 x_tenant_id: str = Header(default=""),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    """portal may be 'auto' (detected from sender/subject)."""
    tenant_id = _tenant(user, db, x_tenant_id)
    row, duplicate = _call(portal_intake.ingest_email, db, tenant_id,
                           portal, body)
    return {"portal_lead": portal_intake.portal_lead_dict(row),
            "duplicate": duplicate}


@router.get("/portal-leads")
def list_portal_leads(source: Optional[str] = Query(default=None),
                      status: Optional[str] = Query(default="new"),
                      limit: int = Query(default=50, ge=1, le=100),
                      offset: int = Query(default=0, ge=0),
                      user: User = Depends(current_user),
                      x_tenant_id: str = Header(default=""),
                      db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    rows, total = _call(portal_intake.list_portal_leads, db, tenant_id,
                        source=source, status=status, limit=limit,
                        offset=offset)
    return {"portal_leads": [portal_intake.portal_lead_dict(r) for r in rows],
            "total": total, "limit": limit, "offset": offset}


@router.get("/portal-leads/{portal_lead_id}")
def get_portal_lead(portal_lead_id: int, user: User = Depends(current_user),
                    x_tenant_id: str = Header(default=""),
                    db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    row = _call(portal_intake.get_portal_lead, db, tenant_id, portal_lead_id)
    events = _call(portal_intake.list_intake_events, db, tenant_id,
                   portal_lead_id)
    return {"portal_lead": portal_intake.portal_lead_dict(row),
            "events": [portal_intake.intake_event_dict(e) for e in events]}


# ----------------------------------------------------------------- journeys
@router.get("/journeys")
def journey_catalog(user: User = Depends(current_user),
                    x_tenant_id: str = Header(default=""),
                    db: Session = Depends(get_db)) -> Dict[str, Any]:
    _tenant(user, db, x_tenant_id)
    return journeys.catalog()


@router.get("/journeys/kpis")
def journey_kpis(user: User = Depends(current_user),
                 x_tenant_id: str = Header(default=""),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return journeys.journey_kpis(db, tenant_id)


@router.get("/journeys/{kind}/{entity_id}")
def journey_view(kind: str, entity_id: int,
                 user: User = Depends(current_user),
                 x_tenant_id: str = Header(default=""),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(user, db, x_tenant_id)
    return _call(journeys.journey_view, db, tenant_id, kind, entity_id)
