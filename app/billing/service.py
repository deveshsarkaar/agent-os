"""Billing service (M6): subscriptions, metering, invoices, licences.

No live payment calls anywhere: plan changes and invoice payment are
state transitions recorded here; collecting money stays with whatever
gateway the operator wires up outside this package.

Tenant isolation: every query carries an explicit ``tenant_id``
predicate (the ORM guard/RLS are the second layer). Platform-admin
functions take the target tenant explicitly and must only be called
from the admin routes after the allowlist check; they run on an
unbound (system) session and audit-log against the target tenant.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    AuditEvent,
    BillingUsageEvent,
    Invoice,
    InvoiceLineItem,
    Licence,
    Membership,
    Tenant,
    TenantSubscription,
    User,
    utcnow,
)
from .plans import DEFAULT_PLAN, DEFAULT_TAX_RATE_BPS, METRICS, get_plan, plan_payload

SUBSCRIPTION_STATUSES = ("trialing", "active", "past_due", "cancelled")
INVOICE_TRANSITIONS = {
    "draft": ("issued", "void"),
    "issued": ("paid", "void"),
    "paid": (),
    "void": (),
}


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    """SQLite hands back naive datetimes; everything here is UTC."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _iso(value: Optional[datetime]) -> Optional[str]:
    value = _aware(value)
    return value.isoformat() if value else None


def audit(db: Session, tenant_id: int, actor: str, action: str,
          target: str, meta: Dict[str, Any]) -> None:
    db.add(AuditEvent(tenant_id=tenant_id, actor=actor, action=action,
                      target=target, meta=json.dumps(meta, ensure_ascii=False)))


# ------------------------------------------------------------- admin gate
def platform_admin_emails() -> set:
    """PLATFORM_ADMIN_EMAILS allowlist, read per request (no restart)."""
    raw = os.getenv("PLATFORM_ADMIN_EMAILS", "")
    return {part.strip().lower() for part in raw.split(",") if part.strip()}


def is_platform_admin(user: User) -> bool:
    return bool(user and user.email
                and user.email.strip().lower() in platform_admin_emails())


def require_platform_admin(user: User) -> User:
    if not is_platform_admin(user):
        raise HTTPException(status_code=403, detail="platform admin only")
    return user


# ------------------------------------------------------------ subscription
def get_or_create_subscription(db: Session, tenant_id: int) -> TenantSubscription:
    """The tenant's subscription; a tenant without one is on Free.

    Caller commits. Provisioning is lazy so existing tenants need no
    backfill migration.
    """
    sub = db.scalar(select(TenantSubscription).where(
        TenantSubscription.tenant_id == tenant_id))
    if sub is None:
        now = utcnow()
        plan = get_plan(DEFAULT_PLAN)
        sub = TenantSubscription(
            tenant_id=tenant_id, plan_key=DEFAULT_PLAN, status="active",
            seats=plan["seats"], current_period_start=now,
            current_period_end=now + timedelta(days=30))
        db.add(sub)
        db.flush()
    return sub


def subscription_payload(db: Session, sub: TenantSubscription) -> Dict[str, Any]:
    plan = get_plan(sub.plan_key) or get_plan(DEFAULT_PLAN)
    return {
        "tenant_id": sub.tenant_id, "plan_key": sub.plan_key,
        "plan": plan_payload(plan), "status": sub.status,
        "seats": sub.seats,
        "current_period_start": _iso(sub.current_period_start),
        "current_period_end": _iso(sub.current_period_end),
        "cancel_at_period_end": bool(sub.cancel_at_period_end),
        "usage": usage_summary(db, sub.tenant_id),
    }


def change_plan(db: Session, tenant_id: int, plan_key: str,
                actor: str, status: Optional[str] = None,
                seats: Optional[int] = None) -> TenantSubscription:
    plan = get_plan(plan_key)
    if plan is None:
        raise HTTPException(status_code=422, detail="unknown plan: %s" % plan_key)
    if status is not None and status not in SUBSCRIPTION_STATUSES:
        raise HTTPException(status_code=422,
                            detail="status must be one of %s"
                            % ", ".join(SUBSCRIPTION_STATUSES))
    if seats is not None and seats < 1:
        raise HTTPException(status_code=422, detail="seats must be >= 1")
    sub = get_or_create_subscription(db, tenant_id)
    previous = sub.plan_key
    now = utcnow()
    sub.plan_key = plan["key"]
    sub.status = status or "active"
    sub.seats = seats if seats is not None else plan["seats"]
    sub.current_period_start = now
    sub.current_period_end = now + timedelta(days=30)
    sub.cancel_at_period_end = False
    sub.updated_at = now
    audit(db, tenant_id, actor, "billing.plan_changed",
          "tenant:%s" % tenant_id,
          {"from": previous, "to": plan["key"], "status": sub.status,
           "seats": sub.seats})
    db.flush()
    return sub


def cancel_subscription(db: Session, tenant_id: int, actor: str,
                        at_period_end: bool = True) -> TenantSubscription:
    sub = get_or_create_subscription(db, tenant_id)
    if at_period_end:
        sub.cancel_at_period_end = True
    else:
        sub.status = "cancelled"
        sub.cancel_at_period_end = False
    sub.updated_at = utcnow()
    audit(db, tenant_id, actor, "billing.subscription_cancelled",
          "tenant:%s" % tenant_id, {"at_period_end": at_period_end})
    db.flush()
    return sub


# ---------------------------------------------------------------- metering
def period_bounds(period: Optional[str] = None,
                  now: Optional[datetime] = None):
    """(label, start, end) for a YYYY-MM period; default current UTC month."""
    if period:
        try:
            start = datetime.strptime(period, "%Y-%m").replace(
                tzinfo=timezone.utc)
        except ValueError:
            raise HTTPException(status_code=422,
                                detail="period must be YYYY-MM")
    else:
        now = _aware(now) or utcnow()
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start.replace(year=start.year + 1, month=1) if start.month == 12
           else start.replace(month=start.month + 1))
    return start.strftime("%Y-%m"), start, end


def usage_aggregate(db: Session, tenant_id: int,
                    period: Optional[str] = None) -> Dict[str, int]:
    label, start, end = period_bounds(period)
    rows = db.execute(
        select(BillingUsageEvent.metric,
               func.coalesce(func.sum(BillingUsageEvent.quantity), 0))
        .where(BillingUsageEvent.tenant_id == tenant_id,
               BillingUsageEvent.occurred_at >= start,
               BillingUsageEvent.occurred_at < end)
        .group_by(BillingUsageEvent.metric)).all()
    used = {metric: 0 for metric in METRICS}
    for metric, total in rows:
        used[metric] = int(total or 0)
    return used


def usage_summary(db: Session, tenant_id: int,
                  period: Optional[str] = None) -> Dict[str, Any]:
    label, _, _ = period_bounds(period)
    sub = get_or_create_subscription(db, tenant_id)
    plan = get_plan(sub.plan_key) or get_plan(DEFAULT_PLAN)
    used = usage_aggregate(db, tenant_id, label)
    metrics = {}
    for metric in METRICS:
        limit = plan["limits"].get(metric)
        metrics[metric] = {
            "used": used[metric], "limit": limit,
            "remaining": None if limit is None else max(limit - used[metric], 0),
            "over_quota": limit is not None and used[metric] >= limit,
        }
    return {"tenant_id": tenant_id, "period": label,
            "plan_key": sub.plan_key, "metrics": metrics}


def check_quota(db: Session, tenant_id: int, metric: str,
                quantity: int = 1,
                period: Optional[str] = None) -> Dict[str, Any]:
    if metric not in METRICS:
        raise HTTPException(status_code=422, detail="unknown metric: %s" % metric)
    if quantity < 1:
        raise HTTPException(status_code=422, detail="quantity must be >= 1")
    summary = usage_summary(db, tenant_id, period)
    cell = summary["metrics"][metric]
    allowed = cell["limit"] is None or cell["used"] + quantity <= cell["limit"]
    return {"tenant_id": tenant_id, "period": summary["period"],
            "metric": metric, "quantity": quantity, "used": cell["used"],
            "limit": cell["limit"], "remaining": cell["remaining"],
            "allowed": allowed}


def record_usage(db: Session, tenant_id: int, metric: str, quantity: int,
                 idempotency_key: str, meta: Optional[Dict[str, Any]] = None,
                 occurred_at: Optional[datetime] = None,
                 enforce_quota: bool = False) -> Dict[str, Any]:
    """Record one metered event; same idempotency key never double-counts."""
    if metric not in METRICS:
        raise HTTPException(status_code=422, detail="unknown metric: %s" % metric)
    if quantity < 1:
        raise HTTPException(status_code=422, detail="quantity must be >= 1")
    if not (idempotency_key or "").strip():
        raise HTTPException(status_code=422,
                            detail="idempotency_key is required")
    existing = db.scalar(select(BillingUsageEvent).where(
        BillingUsageEvent.tenant_id == tenant_id,
        BillingUsageEvent.idempotency_key == idempotency_key))
    if existing is not None:
        return {"id": existing.id, "tenant_id": tenant_id,
                "metric": existing.metric, "quantity": existing.quantity,
                "idempotency_key": existing.idempotency_key,
                "occurred_at": _iso(existing.occurred_at),
                "deduplicated": True}
    when = _aware(occurred_at) or utcnow()
    if enforce_quota:
        period = when.strftime("%Y-%m")
        quota = check_quota(db, tenant_id, metric, quantity, period)
        if not quota["allowed"]:
            raise HTTPException(status_code=402, detail={
                "code": "quota_exceeded", "metric": metric,
                "used": quota["used"], "limit": quota["limit"],
                "message": "Monthly %s quota exceeded (%s/%s). "
                           "Plan upgrade karo ya agle period tak ruko."
                           % (metric, quota["used"], quota["limit"])})
    event = BillingUsageEvent(
        tenant_id=tenant_id, metric=metric, quantity=quantity,
        idempotency_key=idempotency_key,
        meta=json.dumps(meta or {}, ensure_ascii=False), occurred_at=when)
    db.add(event)
    db.flush()
    return {"id": event.id, "tenant_id": tenant_id, "metric": metric,
            "quantity": quantity, "idempotency_key": idempotency_key,
            "occurred_at": _iso(event.occurred_at), "deduplicated": False}


# ---------------------------------------------------------------- invoices
def _invoice_payload(db: Session, invoice: Invoice) -> Dict[str, Any]:
    items = list(db.scalars(select(InvoiceLineItem).where(
        InvoiceLineItem.tenant_id == invoice.tenant_id,
        InvoiceLineItem.invoice_id == invoice.id)
        .order_by(InvoiceLineItem.id)))
    return {
        "id": invoice.id, "tenant_id": invoice.tenant_id,
        "number": invoice.number, "status": invoice.status,
        "currency": invoice.currency, "plan_key": invoice.plan_key,
        "period_label": invoice.period_label,
        "line_items": [{"id": item.id, "description": item.description,
                        "quantity": item.quantity,
                        "unit_amount_minor": item.unit_amount_minor,
                        "amount_minor": item.amount_minor} for item in items],
        "subtotal_minor": invoice.subtotal_minor,
        "tax_rate_bps": invoice.tax_rate_bps,
        "tax_minor": invoice.tax_minor, "total_minor": invoice.total_minor,
        "issued_at": _iso(invoice.issued_at), "due_at": _iso(invoice.due_at),
        "paid_at": _iso(invoice.paid_at),
        "created_at": _iso(invoice.created_at),
    }


def create_invoice(db: Session, tenant_id: int, line_items: List[Dict[str, Any]],
                   actor: str, tax_rate_bps: int = DEFAULT_TAX_RATE_BPS,
                   currency: str = "INR", plan_key: str = "",
                   period_label: str = "", due_days: int = 15,
                   issue: bool = False) -> Dict[str, Any]:
    if not line_items:
        raise HTTPException(status_code=422,
                            detail="at least one line item is required")
    if tax_rate_bps < 0 or tax_rate_bps > 10000:
        raise HTTPException(status_code=422,
                            detail="tax_rate_bps must be 0..10000")
    cleaned = []
    for item in line_items:
        description = str(item.get("description") or "").strip()
        quantity = int(item.get("quantity") or 0)
        unit = int(item.get("unit_amount_minor") or 0)
        if not description or quantity < 1 or unit < 0:
            raise HTTPException(
                status_code=422,
                detail="line item needs description, quantity >= 1, "
                       "unit_amount_minor >= 0")
        cleaned.append((description, quantity, unit, quantity * unit))
    subtotal = sum(amount for _, _, _, amount in cleaned)
    # Round half up to the nearest paise.
    tax = (subtotal * tax_rate_bps + 5000) // 10000
    now = utcnow()
    invoice = Invoice(
        tenant_id=tenant_id, number="PENDING", status="draft",
        currency=(currency or "INR").upper()[:3], plan_key=plan_key,
        period_label=period_label, subtotal_minor=subtotal,
        tax_rate_bps=tax_rate_bps, tax_minor=tax,
        total_minor=subtotal + tax,
        due_at=now + timedelta(days=max(due_days, 0)))
    db.add(invoice)
    db.flush()  # id first, so the number is stable and unique
    invoice.number = "INV-%06d" % invoice.id
    for description, quantity, unit, amount in cleaned:
        db.add(InvoiceLineItem(
            tenant_id=tenant_id, invoice_id=invoice.id,
            description=description, quantity=quantity,
            unit_amount_minor=unit, amount_minor=amount))
    if issue:
        invoice.status = "issued"
        invoice.issued_at = now
    audit(db, tenant_id, actor, "billing.invoice_created",
          "invoice:%s" % invoice.number,
          {"status": invoice.status, "total_minor": invoice.total_minor,
           "currency": invoice.currency})
    db.flush()
    return _invoice_payload(db, invoice)


def create_plan_invoice(db: Session, tenant_id: int, actor: str,
                        tax_rate_bps: int = DEFAULT_TAX_RATE_BPS,
                        issue: bool = True) -> Dict[str, Any]:
    sub = get_or_create_subscription(db, tenant_id)
    plan = get_plan(sub.plan_key) or get_plan(DEFAULT_PLAN)
    label, _, _ = period_bounds()
    return create_invoice(
        db, tenant_id,
        [{"description": "%s plan (%s)" % (plan["name"], label),
          "quantity": 1, "unit_amount_minor": plan["price_minor"]}],
        actor, tax_rate_bps=tax_rate_bps, currency=plan["currency"],
        plan_key=plan["key"], period_label=label, issue=issue)


def list_invoices(db: Session, tenant_id: int,
                  status: Optional[str] = None) -> List[Dict[str, Any]]:
    query = select(Invoice).where(Invoice.tenant_id == tenant_id)
    if status:
        if status not in INVOICE_TRANSITIONS:
            raise HTTPException(status_code=422,
                                detail="unknown invoice status: %s" % status)
        query = query.where(Invoice.status == status)
    rows = list(db.scalars(query.order_by(Invoice.id.desc())))
    return [_invoice_payload(db, row) for row in rows]


def get_invoice(db: Session, tenant_id: int, invoice_id: int) -> Invoice:
    invoice = db.scalar(select(Invoice).where(
        Invoice.tenant_id == tenant_id, Invoice.id == invoice_id))
    if invoice is None:  # another tenant's invoice reads as missing
        raise HTTPException(status_code=404, detail="invoice not found")
    return invoice


def transition_invoice(db: Session, tenant_id: int, invoice_id: int,
                       target: str, actor: str) -> Dict[str, Any]:
    invoice = get_invoice(db, tenant_id, invoice_id)
    if target not in INVOICE_TRANSITIONS.get(invoice.status, ()):
        raise HTTPException(
            status_code=409,
            detail="invoice %s cannot go %s -> %s"
                   % (invoice.number, invoice.status, target))
    now = utcnow()
    invoice.status = target
    if target == "issued":
        invoice.issued_at = now
    elif target == "paid":
        invoice.paid_at = now
    invoice.updated_at = now
    audit(db, tenant_id, actor, "billing.invoice_%s" % target,
          "invoice:%s" % invoice.number, {"total_minor": invoice.total_minor})
    db.flush()
    return _invoice_payload(db, invoice)


# ---------------------------------------------------------------- licences
def hash_licence_key(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode()).hexdigest()


def licence_payload(licence: Licence) -> Dict[str, Any]:
    """Never the plaintext, never the hash -- prefix identifies the key."""
    return {
        "id": licence.id, "tenant_id": licence.tenant_id,
        "key_prefix": licence.key_prefix, "label": licence.label,
        "plan_key": licence.plan_key, "seats": licence.seats,
        "status": licence.status, "expires_at": _iso(licence.expires_at),
        "last_validated_at": _iso(licence.last_validated_at),
        "revoked_at": _iso(licence.revoked_at),
        "created_by": licence.created_by,
        "created_at": _iso(licence.created_at),
    }


def issue_licence(db: Session, tenant_id: int, actor: str, label: str = "",
                  plan_key: Optional[str] = None, seats: Optional[int] = None,
                  expires_at: Optional[datetime] = None,
                  valid_days: Optional[int] = None) -> Dict[str, Any]:
    """Issue a licence; the plaintext key is returned exactly once."""
    sub = get_or_create_subscription(db, tenant_id)
    plan = get_plan(plan_key) if plan_key else get_plan(sub.plan_key)
    if plan is None:
        raise HTTPException(status_code=422, detail="unknown plan: %s" % plan_key)
    seat_count = seats if seats is not None else sub.seats
    if seat_count < 1:
        raise HTTPException(status_code=422, detail="seats must be >= 1")
    expiry = _aware(expires_at)
    if expiry is None and valid_days is not None:
        if valid_days < 1:
            raise HTTPException(status_code=422, detail="valid_days must be >= 1")
        expiry = utcnow() + timedelta(days=valid_days)
    plaintext = "lic_" + secrets.token_urlsafe(32)
    licence = Licence(
        tenant_id=tenant_id, key_hash=hash_licence_key(plaintext),
        key_prefix=plaintext[:12], label=(label or "")[:200],
        plan_key=plan["key"], seats=seat_count, status="active",
        expires_at=expiry, created_by=actor)
    db.add(licence)
    db.flush()
    audit(db, tenant_id, actor, "billing.licence_issued",
          "licence:%s" % licence.id,
          {"key_prefix": licence.key_prefix, "plan_key": plan["key"],
           "seats": seat_count, "expires_at": _iso(expiry)})
    payload = licence_payload(licence)
    payload["licence_key"] = plaintext  # shown once, never stored
    payload["warning"] = "Save this key now; it is shown only once."
    return payload


def list_licences(db: Session, tenant_id: int) -> List[Dict[str, Any]]:
    rows = list(db.scalars(select(Licence).where(
        Licence.tenant_id == tenant_id).order_by(Licence.id.desc())))
    return [licence_payload(row) for row in rows]


def revoke_licence(db: Session, tenant_id: int, licence_id: int,
                   actor: str) -> Dict[str, Any]:
    licence = db.scalar(select(Licence).where(
        Licence.tenant_id == tenant_id, Licence.id == licence_id))
    if licence is None:  # another tenant's licence reads as missing
        raise HTTPException(status_code=404, detail="licence not found")
    if licence.status != "revoked":
        licence.status = "revoked"
        licence.revoked_at = utcnow()
        audit(db, tenant_id, actor, "billing.licence_revoked",
              "licence:%s" % licence.id, {"key_prefix": licence.key_prefix})
        db.flush()
    return licence_payload(licence)


def validate_licence(db: Session, plaintext: str,
                     seats_used: Optional[int] = None) -> Dict[str, Any]:
    """Validate by key alone (the key is the credential).

    Runs on an unbound session: the tenant is resolved from the hashed
    key, never from client input. Only minimal fields come back.
    """
    key = (plaintext or "").strip()
    if not key:
        raise HTTPException(status_code=422, detail="licence_key is required")
    licence = db.scalar(select(Licence).where(
        Licence.key_hash == hash_licence_key(key)))
    if licence is None:
        return {"valid": False, "reason": "not_found"}
    base = {"tenant_id": licence.tenant_id, "plan_key": licence.plan_key,
            "seats": licence.seats, "expires_at": _iso(licence.expires_at)}
    if licence.status == "revoked":
        return dict(base, valid=False, reason="revoked")
    expiry = _aware(licence.expires_at)
    if expiry is not None and expiry <= utcnow():
        return dict(base, valid=False, reason="expired")
    if seats_used is not None and seats_used > licence.seats:
        return dict(base, valid=False, reason="seats_exceeded",
                    seats_used=seats_used)
    licence.last_validated_at = utcnow()
    db.flush()
    return dict(base, valid=True, reason="ok")


# ----------------------------------------------------------- admin console
def _tenant_or_404(db: Session, tenant_id: int) -> Tenant:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant


def admin_tenant_row(db: Session, tenant: Tenant) -> Dict[str, Any]:
    sub = get_or_create_subscription(db, tenant.id)
    members = int(db.scalar(select(func.count()).select_from(Membership)
                            .where(Membership.tenant_id == tenant.id)) or 0)
    return {"tenant_id": tenant.id, "slug": tenant.slug, "name": tenant.name,
            "pack_key": tenant.pack_key or "", "members": members,
            "plan_key": sub.plan_key, "subscription_status": sub.status,
            "seats": sub.seats, "created_at": _iso(tenant.created_at)}


def admin_list_tenants(db: Session, limit: int = 50, offset: int = 0,
                       q: str = "") -> Dict[str, Any]:
    limit = min(max(limit, 1), 200)
    offset = max(offset, 0)
    query = select(Tenant)
    if q:
        like = "%%%s%%" % q.strip().lower()
        query = query.where(func.lower(Tenant.name).like(like)
                            | func.lower(Tenant.slug).like(like))
    total = int(db.scalar(select(func.count()).select_from(
        query.subquery())) or 0)
    rows = list(db.scalars(query.order_by(Tenant.id)
                           .limit(limit).offset(offset)))
    return {"total": total, "limit": limit, "offset": offset,
            "tenants": [admin_tenant_row(db, row) for row in rows]}


def admin_tenant_detail(db: Session, tenant_id: int,
                        actor: str) -> Dict[str, Any]:
    tenant = _tenant_or_404(db, tenant_id)
    sub = get_or_create_subscription(db, tenant_id)
    invoices = list_invoices(db, tenant_id)
    audit(db, tenant_id, actor, "admin.tenant_viewed",
          "tenant:%s" % tenant_id, {})
    db.flush()
    return {
        "tenant": admin_tenant_row(db, tenant),
        "subscription": subscription_payload(db, sub),
        "usage": usage_summary(db, tenant_id),
        "licences": list_licences(db, tenant_id),
        "invoices": invoices,
        "invoice_totals": {
            status: sum(inv["total_minor"] for inv in invoices
                        if inv["status"] == status)
            for status in INVOICE_TRANSITIONS},
    }


def admin_usage_overview(db: Session,
                         period: Optional[str] = None) -> Dict[str, Any]:
    label, start, end = period_bounds(period)
    rows = db.execute(
        select(BillingUsageEvent.tenant_id, BillingUsageEvent.metric,
               func.coalesce(func.sum(BillingUsageEvent.quantity), 0))
        .where(BillingUsageEvent.occurred_at >= start,
               BillingUsageEvent.occurred_at < end)
        .group_by(BillingUsageEvent.tenant_id, BillingUsageEvent.metric)).all()
    per_tenant: Dict[int, Dict[str, int]] = {}
    totals = {metric: 0 for metric in METRICS}
    for tenant_id, metric, total in rows:
        per_tenant.setdefault(
            tenant_id, {name: 0 for name in METRICS})[metric] = int(total or 0)
        totals[metric] += int(total or 0)
    tenants = []
    for tenant_id in sorted(per_tenant):
        tenant = db.get(Tenant, tenant_id)
        sub = get_or_create_subscription(db, tenant_id)
        tenants.append({
            "tenant_id": tenant_id,
            "slug": tenant.slug if tenant else "",
            "name": tenant.name if tenant else "",
            "plan_key": sub.plan_key, "usage": per_tenant[tenant_id]})
    return {"period": label, "totals": totals, "tenants": tenants}
