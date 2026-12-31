"""Channel-partner onboarding (KYC + approval), lead distribution
(territory / round-robin with audit) and commission tracking with
reminder generation.  Reminders are generated rows only -- no message
is ever sent from here."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..integrations.adapters._portals import normalize_email, normalize_phone
from ..leads import Lead
from . import (
    COMMISSION_STATUSES, PARTNER_STATUSES, BuilderProject, ChannelPartner,
    Commission, InventoryUnit, LeadAssignment,
)
from .common import (
    ValidationError, bps_of, cancel_pending_reminders, clean, emit,
    ensure_schema, generate_reminders, get_row, iso, opt_bool, opt_date,
    opt_int, opt_text, page, parse_date, require_int, require_text,
)

_IFSC = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
_GSTIN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_LAST4 = re.compile(r"^[A-Za-z0-9]{4}$")

COMMISSION_TRANSITIONS = {
    "accrued": {"invoiced", "due", "cancelled"},
    "invoiced": {"due", "paid", "cancelled"},
    "due": {"paid", "cancelled"},
    "paid": set(),
    "cancelled": set(),
}


def _territories(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [part for part in value.split(",")]
    if not isinstance(value, list):
        raise ValidationError("territories must be a list")
    out = []
    for item in value:
        text = clean(item, 200).lower()
        if text and text not in out:
            out.append(text)
    return out[:50]


def kyc_checklist(partner: ChannelPartner) -> Dict[str, bool]:
    """Approval gate: PAN, ID proof, bank details and a signed
    agreement.  RERA agent id is recorded but not gated (requirements
    vary by state); only last-4 fragments are ever stored."""
    return {
        "pan": bool(partner.pan_last4),
        "id_proof": bool(partner.id_proof_type and partner.id_proof_last4),
        "bank": bool(partner.bank_account_last4 and partner.ifsc),
        "agreement": bool(partner.agreement_signed),
        "rera_agent_id": bool(partner.rera_agent_id),
    }


def kyc_complete(partner: ChannelPartner) -> bool:
    checklist = kyc_checklist(partner)
    return all(checklist[key] for key in ("pan", "id_proof", "bank", "agreement"))


def partner_dict(row: ChannelPartner) -> Dict[str, Any]:
    try:
        territories = json.loads(row.territories or "[]")
    except ValueError:
        territories = []
    return {"id": row.id, "tenant_id": row.tenant_id, "name": row.name,
            "firm_name": row.firm_name, "phone": row.phone,
            "email": row.email, "city": row.city, "territories": territories,
            "rera_agent_id": row.rera_agent_id,
            "pan_last4": row.pan_last4, "id_proof_type": row.id_proof_type,
            "id_proof_last4": row.id_proof_last4,
            "bank_account_last4": row.bank_account_last4, "ifsc": row.ifsc,
            "gstin": row.gstin, "agreement_signed": bool(row.agreement_signed),
            "kyc_checklist": kyc_checklist(row), "kyc_complete": kyc_complete(row),
            "status": row.status, "commission_bps": row.commission_bps,
            "max_active_leads": row.max_active_leads,
            "assignments_count": row.assignments_count,
            "last_assigned_at": iso(row.last_assigned_at),
            "rejection_reason": row.rejection_reason,
            "approved_at": iso(row.approved_at),
            "created_at": iso(row.created_at), "updated_at": iso(row.updated_at)}


def _apply_kyc(row: ChannelPartner, fields: Dict[str, Any]) -> None:
    for key in ("pan_last4", "id_proof_last4", "bank_account_last4"):
        if key in fields and fields[key] is not None:
            value = clean(fields[key], 32)
            if value and not _LAST4.match(value):
                raise ValidationError("%s must be exactly 4 characters" % key)
            setattr(row, key, value)
    if "id_proof_type" in fields:
        row.id_proof_type = opt_text(fields, "id_proof_type", 40)
    if "ifsc" in fields and fields["ifsc"] is not None:
        value = clean(fields["ifsc"], 11).upper()
        if value and not _IFSC.match(value):
            raise ValidationError("ifsc is not a valid IFSC code")
        row.ifsc = value
    if "gstin" in fields and fields["gstin"] is not None:
        value = clean(fields["gstin"], 15).upper()
        if value and not _GSTIN.match(value):
            raise ValidationError("gstin is not a valid GSTIN")
        row.gstin = value
    if "rera_agent_id" in fields:
        row.rera_agent_id = opt_text(fields, "rera_agent_id", 80)
    if "agreement_signed" in fields:
        row.agreement_signed = opt_bool(fields, "agreement_signed")


def create_partner(db: Session, tenant_id: int,
                   fields: Dict[str, Any]) -> ChannelPartner:
    ensure_schema(db)
    phone = normalize_phone(fields.get("phone"))
    if not phone:
        raise ValidationError("phone must be a valid phone number")
    email = None
    if fields.get("email"):
        email = normalize_email(fields.get("email"))
        if not email:
            raise ValidationError("email is not valid")
    row = ChannelPartner(
        tenant_id=tenant_id, name=require_text(fields, "name"),
        firm_name=opt_text(fields, "firm_name"), phone=phone, email=email,
        city=opt_text(fields, "city", 120),
        territories=json.dumps(_territories(fields.get("territories"))),
        commission_bps=opt_int(fields, "commission_bps", minimum=0,
                               maximum=10000, default=200),
        max_active_leads=opt_int(fields, "max_active_leads", minimum=0,
                                 default=0),
        status="applied")
    _apply_kyc(row, fields)
    if kyc_complete(row):
        row.status = "kyc_pending"
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ValidationError(
            "a partner with this phone or email already exists") from None
    emit(db, tenant_id, "realestate.partner.created", "partner:%d" % row.id,
         {"name": row.name, "status": row.status})
    db.commit()
    return row


def get_partner(db: Session, tenant_id: int, partner_id: int) -> ChannelPartner:
    ensure_schema(db)
    return get_row(db, ChannelPartner, tenant_id, partner_id, "partner")


def list_partners(db: Session, tenant_id: int, *,
                  status: Optional[str] = None, city: Optional[str] = None,
                  limit: int = 50, offset: int = 0
                  ) -> Tuple[List[ChannelPartner], int]:
    ensure_schema(db)
    limit, offset = page(limit, offset)
    stmt = select(ChannelPartner).where(ChannelPartner.tenant_id == tenant_id)
    if status:
        if status not in PARTNER_STATUSES:
            raise ValidationError("unknown partner status")
        stmt = stmt.where(ChannelPartner.status == status)
    if city:
        stmt = stmt.where(func.lower(ChannelPartner.city) == city.strip().lower())
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(stmt.order_by(ChannelPartner.id.desc())
                      .limit(limit).offset(offset)).all()
    return list(rows), total


def update_partner(db: Session, tenant_id: int, partner_id: int,
                   fields: Dict[str, Any]) -> ChannelPartner:
    """Profile/KYC patch.  Status moves only via the approval actions."""
    ensure_schema(db)
    row = get_row(db, ChannelPartner, tenant_id, partner_id, "partner")
    if not fields:
        raise ValidationError("no fields to update")
    if "name" in fields:
        row.name = require_text(fields, "name")
    if "firm_name" in fields:
        row.firm_name = opt_text(fields, "firm_name")
    if "city" in fields:
        row.city = opt_text(fields, "city", 120)
    if "territories" in fields:
        row.territories = json.dumps(_territories(fields.get("territories")))
    if "commission_bps" in fields:
        row.commission_bps = opt_int(fields, "commission_bps", minimum=0,
                                     maximum=10000, default=row.commission_bps)
    if "max_active_leads" in fields:
        row.max_active_leads = opt_int(fields, "max_active_leads", minimum=0,
                                       default=row.max_active_leads)
    if "email" in fields:
        if fields["email"]:
            email = normalize_email(fields["email"])
            if not email:
                raise ValidationError("email is not valid")
            row.email = email
        else:
            row.email = None
    _apply_kyc(row, fields)
    if row.status == "applied" and kyc_complete(row):
        row.status = "kyc_pending"
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ValidationError(
            "a partner with this phone or email already exists") from None
    emit(db, tenant_id, "realestate.partner.updated", "partner:%d" % row.id,
         {"status": row.status, "kyc_complete": kyc_complete(row)})
    db.commit()
    return row


def set_partner_status(db: Session, tenant_id: int, partner_id: int,
                       action: str, reason: str = "") -> ChannelPartner:
    """approve / reject / suspend / reinstate, with the KYC gate on
    approve and reinstate.  Repeating the current state is a no-op."""
    ensure_schema(db)
    row = get_row(db, ChannelPartner, tenant_id, partner_id, "partner")
    action = (action or "").strip().lower()
    if action == "approve":
        if row.status == "approved":
            return row
        if row.status not in ("applied", "kyc_pending", "rejected"):
            raise ValidationError("cannot approve a %s partner" % row.status)
        if not kyc_complete(row):
            missing = [k for k, ok in kyc_checklist(row).items()
                       if not ok and k != "rera_agent_id"]
            raise ValidationError("KYC incomplete: " + ", ".join(missing))
        row.status = "approved"
        row.approved_at = datetime.now(timezone.utc)
        row.rejection_reason = ""
    elif action == "reject":
        if row.status == "rejected":
            return row
        if row.status == "approved":
            raise ValidationError("suspend an approved partner instead")
        if not clean(reason):
            raise ValidationError("rejection reason is required")
        row.status = "rejected"
        row.rejection_reason = clean(reason, 1000)
    elif action == "suspend":
        if row.status == "suspended":
            return row
        if row.status != "approved":
            raise ValidationError("only an approved partner can be suspended")
        row.status = "suspended"
    elif action == "reinstate":
        if row.status == "approved":
            return row
        if row.status != "suspended":
            raise ValidationError("only a suspended partner can be reinstated")
        if not kyc_complete(row):
            raise ValidationError("KYC incomplete")
        row.status = "approved"
    else:
        raise ValidationError("unknown partner action")
    db.flush()
    emit(db, tenant_id, "realestate.partner." + action,
         "partner:%d" % row.id, {"status": row.status})
    db.commit()
    return row


# ---------------------------------------------------------- lead distribution
def _territory_score(partner: ChannelPartner, city: str, locality: str) -> int:
    """2 = city:locality match, 1 = city match, 0 = no territory match."""
    try:
        territories = json.loads(partner.territories or "[]")
    except ValueError:
        territories = []
    city = city.strip().lower()
    locality = locality.strip().lower()
    score = 0
    for entry in territories:
        entry = str(entry).lower()
        if locality and city and entry == "%s:%s" % (city, locality):
            return 2
        if city and entry in (city, "%s:" % city):
            score = max(score, 1)
        elif city and entry.startswith(city + ":") and not locality:
            score = max(score, 1)
    return score


def _eligible(db: Session, tenant_id: int) -> List[ChannelPartner]:
    rows = db.scalars(select(ChannelPartner).where(
        ChannelPartner.tenant_id == tenant_id,
        ChannelPartner.status == "approved")).all()
    return [row for row in rows
            if not row.max_active_leads
            or row.assignments_count < row.max_active_leads]


def _round_robin_key(partner: ChannelPartner) -> Any:
    last = partner.last_assigned_at
    return (partner.assignments_count,
            last is not None,
            last.isoformat() if last else "",
            partner.id)


def assignment_dict(row: LeadAssignment) -> Dict[str, Any]:
    return {"id": row.id, "tenant_id": row.tenant_id, "lead_id": row.lead_id,
            "lead_ref": row.lead_ref, "partner_id": row.partner_id,
            "previous_partner_id": row.previous_partner_id, "rule": row.rule,
            "city": row.city, "locality": row.locality, "reason": row.reason,
            "created_at": iso(row.created_at)}


def distribute_lead(db: Session, tenant_id: int,
                    fields: Dict[str, Any]) -> LeadAssignment:
    """Assign one lead to a channel partner.

    Modes: ``territory_first`` (default; locality match beats city
    match beats everyone, round-robin inside the winning pool),
    ``territory_only`` (fail when nobody covers the territory) and
    ``round_robin`` (ignore territory).  ``partner_id`` forces a manual
    assignment (still must be approved and under capacity).  Every
    decision writes a LeadAssignment audit row and bumps the partner's
    held-lead count, which is the round-robin fairness key.
    """
    ensure_schema(db)
    city = opt_text(fields, "city", 120)
    locality = opt_text(fields, "locality", 120)
    lead_id = opt_int(fields, "lead_id", minimum=1)
    if lead_id is not None:
        get_row(db, Lead, tenant_id, lead_id, "lead")
    lead_ref = opt_text(fields, "lead_ref", 120)
    if lead_id is None and not lead_ref:
        raise ValidationError("lead_id or lead_ref is required")
    mode = clean(fields.get("mode"), 30).lower() or "territory_first"
    if mode not in ("territory_first", "territory_only", "round_robin"):
        raise ValidationError("unknown distribution mode")

    partner_id = opt_int(fields, "partner_id", minimum=1)
    if partner_id is not None:
        partner = get_row(db, ChannelPartner, tenant_id, partner_id, "partner")
        if partner.status != "approved":
            raise ValidationError("partner is not approved")
        if partner.max_active_leads and \
                partner.assignments_count >= partner.max_active_leads:
            raise ValidationError("partner is at lead capacity")
        rule, reason = "manual", "manually assigned"
    else:
        pool = _eligible(db, tenant_id)
        if not pool:
            raise ValidationError("no approved partner available")
        if mode == "round_robin":
            rule, reason = "round_robin", "round-robin across approved partners"
        else:
            scored = [(partner, _territory_score(partner, city, locality))
                      for partner in pool]
            best = max(score for _partner, score in scored)
            if best == 0 and mode == "territory_only":
                raise ValidationError("no partner covers this territory")
            if best > 0:
                pool = [partner for partner, score in scored if score == best]
                rule = "territory"
                reason = ("locality territory match" if best == 2
                          else "city territory match")
            else:
                rule = "round_robin"
                reason = "no territory match; round-robin fallback"
        partner = sorted(pool, key=_round_robin_key)[0]

    partner.assignments_count += 1
    partner.last_assigned_at = datetime.now(timezone.utc)
    row = LeadAssignment(tenant_id=tenant_id, lead_id=lead_id,
                         lead_ref=lead_ref, partner_id=partner.id,
                         rule=rule, city=city, locality=locality,
                         reason=reason)
    db.add(row)
    db.flush()
    emit(db, tenant_id, "realestate.lead.assigned",
         "assignment:%d" % row.id,
         {"partner_id": partner.id, "rule": rule, "lead_ref": lead_ref})
    db.commit()
    return row


def reassign_lead(db: Session, tenant_id: int, assignment_id: int,
                  partner_id: int, reason: str = "") -> LeadAssignment:
    """Move a lead to another approved partner; counts follow the lead
    and the audit row records the previous partner."""
    ensure_schema(db)
    previous = get_row(db, LeadAssignment, tenant_id, assignment_id, "assignment")
    partner = get_row(db, ChannelPartner, tenant_id, partner_id, "partner")
    if partner.status != "approved":
        raise ValidationError("partner is not approved")
    if partner.id == previous.partner_id:
        raise ValidationError("lead is already with this partner")
    if partner.max_active_leads and \
            partner.assignments_count >= partner.max_active_leads:
        raise ValidationError("partner is at lead capacity")
    old = db.scalar(select(ChannelPartner).where(
        ChannelPartner.id == previous.partner_id,
        ChannelPartner.tenant_id == tenant_id))
    if old is not None:
        old.assignments_count = max(0, old.assignments_count - 1)
    partner.assignments_count += 1
    partner.last_assigned_at = datetime.now(timezone.utc)
    row = LeadAssignment(
        tenant_id=tenant_id, lead_id=previous.lead_id,
        lead_ref=previous.lead_ref, partner_id=partner.id,
        previous_partner_id=previous.partner_id, rule="reassign",
        city=previous.city, locality=previous.locality,
        reason=clean(reason, 300) or "reassigned")
    db.add(row)
    db.flush()
    emit(db, tenant_id, "realestate.lead.reassigned",
         "assignment:%d" % row.id,
         {"partner_id": partner.id, "previous_partner_id": previous.partner_id})
    db.commit()
    return row


def list_assignments(db: Session, tenant_id: int, *,
                     partner_id: Optional[int] = None,
                     limit: int = 50, offset: int = 0) -> List[LeadAssignment]:
    ensure_schema(db)
    limit, offset = page(limit, offset)
    stmt = select(LeadAssignment).where(LeadAssignment.tenant_id == tenant_id)
    if partner_id is not None:
        stmt = stmt.where(LeadAssignment.partner_id == partner_id)
    return list(db.scalars(stmt.order_by(LeadAssignment.id.desc())
                           .limit(limit).offset(offset)).all())


# --------------------------------------------------------------- commissions
def commission_dict(row: Commission,
                    today: Optional[date] = None) -> Dict[str, Any]:
    today = today or datetime.now(timezone.utc).date()
    overdue = bool(row.due_date and row.status in ("accrued", "invoiced", "due")
                   and parse_date(row.due_date) < today)
    return {"id": row.id, "tenant_id": row.tenant_id,
            "partner_id": row.partner_id, "project_id": row.project_id,
            "unit_id": row.unit_id, "deal_ref": row.deal_ref,
            "sale_value": row.sale_value, "commission_bps": row.commission_bps,
            "amount": row.amount, "tds_bps": row.tds_bps,
            "tds_amount": row.amount - row.net_amount,
            "net_amount": row.net_amount, "status": row.status,
            "is_overdue": overdue, "due_date": row.due_date,
            "invoiced_date": row.invoiced_date, "paid_date": row.paid_date,
            "created_at": iso(row.created_at), "updated_at": iso(row.updated_at)}


def create_commission(db: Session, tenant_id: int,
                      fields: Dict[str, Any]) -> Commission:
    ensure_schema(db)
    partner = get_row(db, ChannelPartner, tenant_id,
                      require_int(fields, "partner_id", minimum=1), "partner")
    project_id = opt_int(fields, "project_id", minimum=1)
    if project_id is not None:
        get_row(db, BuilderProject, tenant_id, project_id, "project")
    unit_id = opt_int(fields, "unit_id", minimum=1)
    if unit_id is not None:
        unit = get_row(db, InventoryUnit, tenant_id, unit_id, "unit")
        if project_id is not None and unit.project_id != project_id:
            raise ValidationError("unit belongs to another project")
        project_id = unit.project_id
    sale_value = require_int(fields, "sale_value", minimum=1)
    bps = opt_int(fields, "commission_bps", minimum=0, maximum=10000,
                  default=partner.commission_bps)
    tds_bps = opt_int(fields, "tds_bps", minimum=0, maximum=10000, default=0)
    amount = bps_of(sale_value, bps)
    row = Commission(
        tenant_id=tenant_id, partner_id=partner.id, project_id=project_id,
        unit_id=unit_id, deal_ref=opt_text(fields, "deal_ref", 120),
        sale_value=sale_value, commission_bps=bps, amount=amount,
        tds_bps=tds_bps, net_amount=amount - bps_of(amount, tds_bps),
        status="accrued", due_date=opt_date(fields, "due_date"))
    db.add(row)
    db.flush()
    emit(db, tenant_id, "realestate.commission.created",
         "commission:%d" % row.id,
         {"partner_id": partner.id, "amount": amount, "net_amount": row.net_amount})
    db.commit()
    return row


def list_commissions(db: Session, tenant_id: int, *,
                     partner_id: Optional[int] = None,
                     status: Optional[str] = None, overdue_only: bool = False,
                     today: Optional[date] = None, limit: int = 50,
                     offset: int = 0) -> Tuple[List[Commission], int]:
    ensure_schema(db)
    limit, offset = page(limit, offset)
    today = today or datetime.now(timezone.utc).date()
    stmt = select(Commission).where(Commission.tenant_id == tenant_id)
    if partner_id is not None:
        stmt = stmt.where(Commission.partner_id == partner_id)
    if status:
        if status not in COMMISSION_STATUSES:
            raise ValidationError("unknown commission status")
        stmt = stmt.where(Commission.status == status)
    if overdue_only:
        stmt = stmt.where(Commission.status.in_(("accrued", "invoiced", "due")),
                          Commission.due_date.is_not(None),
                          Commission.due_date < today.isoformat())
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(stmt.order_by(Commission.due_date.is_(None),
                                    Commission.due_date, Commission.id.desc())
                      .limit(limit).offset(offset)).all()
    return list(rows), total


def set_commission_status(db: Session, tenant_id: int, commission_id: int,
                          status: str,
                          fields: Optional[Dict[str, Any]] = None) -> Commission:
    ensure_schema(db)
    fields = fields or {}
    row = get_row(db, Commission, tenant_id, commission_id, "commission")
    target = (status or "").strip().lower()
    if target not in COMMISSION_STATUSES:
        raise ValidationError("unknown commission status")
    if target == row.status:
        return row
    if target not in COMMISSION_TRANSITIONS.get(row.status, set()):
        raise ValidationError(
            "commission cannot move %s -> %s" % (row.status, target))
    today = datetime.now(timezone.utc).date().isoformat()
    if target == "invoiced":
        row.invoiced_date = opt_date(fields, "invoiced_date") or today
    if target == "due" and fields.get("due_date"):
        row.due_date = opt_date(fields, "due_date")
    if target == "paid":
        row.paid_date = opt_date(fields, "paid_date") or today
    row.status = target
    db.flush()
    if target in ("paid", "cancelled"):
        cancel_pending_reminders(db, tenant_id, "commission", row.id)
    emit(db, tenant_id, "realestate.commission.status",
         "commission:%d" % row.id, {"status": target})
    db.commit()
    return row


def generate_commission_reminders(db: Session, tenant_id: int,
                                  commission_id: int,
                                  offsets: Optional[List[int]] = None,
                                  today: Optional[date] = None) -> List[Any]:
    """Reminder schedule for one commission (generation only).  A paid
    or cancelled commission cancels its pending reminders instead."""
    ensure_schema(db)
    row = get_row(db, Commission, tenant_id, commission_id, "commission")
    if row.status in ("paid", "cancelled"):
        cancel_pending_reminders(db, tenant_id, "commission", row.id)
        db.commit()
        return []
    if not row.due_date:
        raise ValidationError("commission has no due_date")
    partner = db.scalar(select(ChannelPartner).where(
        ChannelPartner.id == row.partner_id,
        ChannelPartner.tenant_id == tenant_id))
    recipient = partner.name if partner else "partner:%d" % row.partner_id
    created = generate_reminders(
        db, tenant_id, kind="commission", entity_id=row.id,
        due_date=row.due_date, recipient_ref=recipient,
        message="Commission of Rs %d (net Rs %d) for %s is due on %s."
                % (row.amount, row.net_amount,
                   row.deal_ref or "deal #%d" % row.id, row.due_date),
        offsets=offsets, today=today)
    emit(db, tenant_id, "realestate.commission.reminders",
         "commission:%d" % row.id, {"created": len(created)})
    db.commit()
    return created


def commission_summary(db: Session, tenant_id: int,
                       partner_id: Optional[int] = None) -> Dict[str, Any]:
    ensure_schema(db)
    stmt = select(Commission).where(Commission.tenant_id == tenant_id)
    if partner_id is not None:
        stmt = stmt.where(Commission.partner_id == partner_id)
    rows = list(db.scalars(stmt).all())
    by_status: Dict[str, Dict[str, int]] = {}
    for row in rows:
        bucket = by_status.setdefault(row.status, {"count": 0, "net_amount": 0})
        bucket["count"] += 1
        bucket["net_amount"] += row.net_amount
    outstanding = sum(row.net_amount for row in rows
                      if row.status in ("accrued", "invoiced", "due"))
    return {"partner_id": partner_id, "total": len(rows),
            "by_status": by_status, "outstanding_net_amount": outstanding,
            "paid_net_amount": sum(row.net_amount for row in rows
                                   if row.status == "paid")}


# Re-exported for routes/tests that search partners by contact.
def find_partner_by_contact(db: Session, tenant_id: int,
                            phone: str = "", email: str = ""
                            ) -> Optional[ChannelPartner]:
    ensure_schema(db)
    conditions = []
    normalized = normalize_phone(phone) if phone else None
    if normalized:
        conditions.append(ChannelPartner.phone == normalized)
    normalized_email = normalize_email(email) if email else None
    if normalized_email:
        conditions.append(ChannelPartner.email == normalized_email)
    if not conditions:
        return None
    return db.scalar(select(ChannelPartner).where(
        ChannelPartner.tenant_id == tenant_id, or_(*conditions)))
