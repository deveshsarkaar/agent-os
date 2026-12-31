"""Billing, licence and admin-console routes (M6).

Tenant routes resolve the tenant from the authenticated membership
(``current_tenant_id`` binds the session); a tenant id in a payload is
never honoured. Admin routes (``/api/admin/...``) need a platform
admin -- an authenticated user whose email is in the
``PLATFORM_ADMIN_EMAILS`` allowlist -- and deliberately do NOT bind a
tenant: they act across tenants on explicit ids and audit-log every
tenant-scoped action. Licence validation is by key alone (the key is
the credential; only its SHA-256 is stored).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import current_tenant_id, current_user
from . import service
from .plans import DEFAULT_TAX_RATE_BPS, list_plans

router = APIRouter(tags=["billing"])


def platform_admin(user: User = Depends(current_user)) -> User:
    return service.require_platform_admin(user)


# ------------------------------------------------------------------- plans
@router.get("/api/billing/plans")
def plans(user: User = Depends(current_user)) -> Dict[str, Any]:
    return {"plans": list_plans()}


# ------------------------------------------------------------ subscription
@router.get("/api/billing/subscription")
def read_subscription(tenant_id: int = Depends(current_tenant_id),
                      db: Session = Depends(get_db)) -> Dict[str, Any]:
    sub = service.get_or_create_subscription(db, tenant_id)
    payload = service.subscription_payload(db, sub)
    db.commit()
    return payload


class PlanChangeRequest(BaseModel):
    plan_key: str = Field(min_length=1, max_length=32)
    seats: Optional[int] = Field(default=None, ge=1, le=100000)


@router.post("/api/billing/subscription/change-plan")
def change_plan(req: PlanChangeRequest,
                user: User = Depends(current_user),
                tenant_id: int = Depends(current_tenant_id),
                db: Session = Depends(get_db)) -> Dict[str, Any]:
    sub = service.change_plan(db, tenant_id, req.plan_key,
                              actor=user.email, seats=req.seats)
    payload = service.subscription_payload(db, sub)
    db.commit()
    return payload


class CancelRequest(BaseModel):
    at_period_end: bool = True


@router.post("/api/billing/subscription/cancel")
def cancel(req: CancelRequest, user: User = Depends(current_user),
           tenant_id: int = Depends(current_tenant_id),
           db: Session = Depends(get_db)) -> Dict[str, Any]:
    sub = service.cancel_subscription(db, tenant_id, actor=user.email,
                                      at_period_end=req.at_period_end)
    payload = service.subscription_payload(db, sub)
    db.commit()
    return payload


# ----------------------------------------------------------------- metering
class UsageEventRequest(BaseModel):
    metric: str = Field(min_length=1, max_length=40)
    quantity: int = Field(default=1, ge=1, le=1000000)
    idempotency_key: str = Field(min_length=1, max_length=160)
    meta: Dict[str, Any] = Field(default_factory=dict)
    occurred_at: Optional[datetime] = None
    enforce_quota: bool = False


@router.post("/api/billing/usage/events")
def record_usage(req: UsageEventRequest,
                 tenant_id: int = Depends(current_tenant_id),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    payload = service.record_usage(
        db, tenant_id, req.metric, req.quantity, req.idempotency_key,
        meta=req.meta, occurred_at=req.occurred_at,
        enforce_quota=req.enforce_quota)
    db.commit()
    return payload


@router.get("/api/billing/usage")
def read_usage(period: Optional[str] = Query(default=None),
               tenant_id: int = Depends(current_tenant_id),
               db: Session = Depends(get_db)) -> Dict[str, Any]:
    payload = service.usage_summary(db, tenant_id, period)
    db.commit()
    return payload


@router.get("/api/billing/usage/quota")
def read_quota(metric: str = Query(min_length=1),
               quantity: int = Query(default=1, ge=1),
               period: Optional[str] = Query(default=None),
               tenant_id: int = Depends(current_tenant_id),
               db: Session = Depends(get_db)) -> Dict[str, Any]:
    payload = service.check_quota(db, tenant_id, metric, quantity, period)
    db.commit()
    return payload


# ----------------------------------------------------------------- invoices
class LineItemRequest(BaseModel):
    description: str = Field(min_length=1, max_length=300)
    quantity: int = Field(default=1, ge=1, le=100000)
    unit_amount_minor: int = Field(ge=0)


class InvoiceRequest(BaseModel):
    line_items: List[LineItemRequest] = Field(min_length=1, max_length=100)
    tax_rate_bps: int = Field(default=DEFAULT_TAX_RATE_BPS, ge=0, le=10000)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    period_label: str = Field(default="", max_length=40)
    due_days: int = Field(default=15, ge=0, le=365)
    issue: bool = False


@router.post("/api/billing/invoices")
def create_invoice(req: InvoiceRequest, user: User = Depends(current_user),
                   tenant_id: int = Depends(current_tenant_id),
                   db: Session = Depends(get_db)) -> Dict[str, Any]:
    payload = service.create_invoice(
        db, tenant_id, [item.model_dump() for item in req.line_items],
        actor=user.email, tax_rate_bps=req.tax_rate_bps,
        currency=req.currency, period_label=req.period_label,
        due_days=req.due_days, issue=req.issue)
    db.commit()
    return payload


class PlanInvoiceRequest(BaseModel):
    tax_rate_bps: int = Field(default=DEFAULT_TAX_RATE_BPS, ge=0, le=10000)
    issue: bool = True


@router.post("/api/billing/invoices/from-plan")
def create_plan_invoice(req: PlanInvoiceRequest,
                        user: User = Depends(current_user),
                        tenant_id: int = Depends(current_tenant_id),
                        db: Session = Depends(get_db)) -> Dict[str, Any]:
    payload = service.create_plan_invoice(
        db, tenant_id, actor=user.email, tax_rate_bps=req.tax_rate_bps,
        issue=req.issue)
    db.commit()
    return payload


@router.get("/api/billing/invoices")
def list_invoices(status: Optional[str] = Query(default=None),
                  tenant_id: int = Depends(current_tenant_id),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    return {"invoices": service.list_invoices(db, tenant_id, status)}


@router.get("/api/billing/invoices/{invoice_id}")
def read_invoice(invoice_id: int,
                 tenant_id: int = Depends(current_tenant_id),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    invoice = service.get_invoice(db, tenant_id, invoice_id)
    return service._invoice_payload(db, invoice)


def _transition(invoice_id: int, target: str, user: User, tenant_id: int,
                db: Session) -> Dict[str, Any]:
    payload = service.transition_invoice(db, tenant_id, invoice_id, target,
                                         actor=user.email)
    db.commit()
    return payload


@router.post("/api/billing/invoices/{invoice_id}/issue")
def issue_invoice(invoice_id: int, user: User = Depends(current_user),
                  tenant_id: int = Depends(current_tenant_id),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    return _transition(invoice_id, "issued", user, tenant_id, db)


@router.post("/api/billing/invoices/{invoice_id}/pay")
def pay_invoice(invoice_id: int, user: User = Depends(current_user),
                tenant_id: int = Depends(current_tenant_id),
                db: Session = Depends(get_db)) -> Dict[str, Any]:
    return _transition(invoice_id, "paid", user, tenant_id, db)


@router.post("/api/billing/invoices/{invoice_id}/void")
def void_invoice(invoice_id: int, user: User = Depends(current_user),
                 tenant_id: int = Depends(current_tenant_id),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    return _transition(invoice_id, "void", user, tenant_id, db)


# ----------------------------------------------------------------- licences
class LicenceIssueRequest(BaseModel):
    label: str = Field(default="", max_length=200)
    plan_key: Optional[str] = Field(default=None, max_length=32)
    seats: Optional[int] = Field(default=None, ge=1, le=100000)
    expires_at: Optional[datetime] = None
    valid_days: Optional[int] = Field(default=None, ge=1, le=3650)


@router.post("/api/billing/licences")
def issue_licence(req: LicenceIssueRequest,
                  user: User = Depends(current_user),
                  tenant_id: int = Depends(current_tenant_id),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    payload = service.issue_licence(
        db, tenant_id, actor=user.email, label=req.label,
        plan_key=req.plan_key, seats=req.seats, expires_at=req.expires_at,
        valid_days=req.valid_days)
    db.commit()
    return payload


@router.get("/api/billing/licences")
def list_licences(tenant_id: int = Depends(current_tenant_id),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    return {"licences": service.list_licences(db, tenant_id)}


@router.post("/api/billing/licences/{licence_id}/revoke")
def revoke_licence(licence_id: int, user: User = Depends(current_user),
                   tenant_id: int = Depends(current_tenant_id),
                   db: Session = Depends(get_db)) -> Dict[str, Any]:
    payload = service.revoke_licence(db, tenant_id, licence_id,
                                     actor=user.email)
    db.commit()
    return payload


class LicenceValidateRequest(BaseModel):
    licence_key: str = Field(min_length=1, max_length=500)
    seats_used: Optional[int] = Field(default=None, ge=0)


@router.post("/api/billing/licences/validate")
def validate_licence(req: LicenceValidateRequest,
                     db: Session = Depends(get_db)) -> Dict[str, Any]:
    # Key-only: no tenant binding, tenant resolved from the hashed key.
    payload = service.validate_licence(db, req.licence_key,
                                       seats_used=req.seats_used)
    db.commit()
    return payload


# ------------------------------------------------------------ admin console
@router.get("/api/admin/tenants")
def admin_tenants(limit: int = Query(default=50, ge=1, le=200),
                  offset: int = Query(default=0, ge=0),
                  q: str = Query(default=""),
                  admin: User = Depends(platform_admin),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    payload = service.admin_list_tenants(db, limit=limit, offset=offset, q=q)
    db.commit()
    return payload


@router.get("/api/admin/tenants/{tenant_id}")
def admin_tenant_detail(tenant_id: int,
                        admin: User = Depends(platform_admin),
                        db: Session = Depends(get_db)) -> Dict[str, Any]:
    payload = service.admin_tenant_detail(db, tenant_id, actor=admin.email)
    db.commit()
    return payload


class AdminPlanChangeRequest(BaseModel):
    plan_key: str = Field(min_length=1, max_length=32)
    status: Optional[str] = Field(default=None, max_length=32)
    seats: Optional[int] = Field(default=None, ge=1, le=100000)


@router.patch("/api/admin/tenants/{tenant_id}/plan")
def admin_change_plan(tenant_id: int, req: AdminPlanChangeRequest,
                      admin: User = Depends(platform_admin),
                      db: Session = Depends(get_db)) -> Dict[str, Any]:
    service._tenant_or_404(db, tenant_id)
    sub = service.change_plan(db, tenant_id, req.plan_key, actor=admin.email,
                              status=req.status, seats=req.seats)
    payload = service.subscription_payload(db, sub)
    db.commit()
    return payload


@router.get("/api/admin/usage/overview")
def admin_usage_overview(period: Optional[str] = Query(default=None),
                         admin: User = Depends(platform_admin),
                         db: Session = Depends(get_db)) -> Dict[str, Any]:
    payload = service.admin_usage_overview(db, period)
    db.commit()
    return payload


@router.get("/api/admin/tenants/{tenant_id}/licences")
def admin_list_licences(tenant_id: int,
                        admin: User = Depends(platform_admin),
                        db: Session = Depends(get_db)) -> Dict[str, Any]:
    service._tenant_or_404(db, tenant_id)
    service.audit(db, tenant_id, admin.email, "admin.licences_viewed",
                  "tenant:%s" % tenant_id, {})
    payload = {"tenant_id": tenant_id,
               "licences": service.list_licences(db, tenant_id)}
    db.commit()
    return payload


@router.post("/api/admin/tenants/{tenant_id}/licences")
def admin_issue_licence(tenant_id: int, req: LicenceIssueRequest,
                        admin: User = Depends(platform_admin),
                        db: Session = Depends(get_db)) -> Dict[str, Any]:
    service._tenant_or_404(db, tenant_id)
    payload = service.issue_licence(
        db, tenant_id, actor=admin.email, label=req.label,
        plan_key=req.plan_key, seats=req.seats, expires_at=req.expires_at,
        valid_days=req.valid_days)
    db.commit()
    return payload


@router.post("/api/admin/tenants/{tenant_id}/licences/{licence_id}/revoke")
def admin_revoke_licence(tenant_id: int, licence_id: int,
                         admin: User = Depends(platform_admin),
                         db: Session = Depends(get_db)) -> Dict[str, Any]:
    service._tenant_or_404(db, tenant_id)
    payload = service.revoke_licence(db, tenant_id, licence_id,
                                     actor=admin.email)
    db.commit()
    return payload


@router.get("/api/admin/tenants/{tenant_id}/invoices")
def admin_list_invoices(tenant_id: int,
                        status: Optional[str] = Query(default=None),
                        admin: User = Depends(platform_admin),
                        db: Session = Depends(get_db)) -> Dict[str, Any]:
    service._tenant_or_404(db, tenant_id)
    service.audit(db, tenant_id, admin.email, "admin.invoices_viewed",
                  "tenant:%s" % tenant_id, {})
    payload = {"tenant_id": tenant_id,
               "invoices": service.list_invoices(db, tenant_id, status)}
    db.commit()
    return payload
