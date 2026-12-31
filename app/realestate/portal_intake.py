"""Portal lead intake hardening on top of the #135 webhook adapters.

#135 verifies a delivery token and maps one webhook payload onto a
canonical lead with a dedupe key -- but stores nothing.  This module
adds the missing half:

* persistence of the canonical lead, tenant-scoped, linked to a row in
  the existing ``leads`` table so downstream flows see it;
* email parsing for the three portals (labelled-field bodies plus
  phone/email fallbacks, portal auto-detection from sender/subject);
* dedupe + merge across deliveries and across portals, with an audit
  event per delivery.  Merge rules, strongest first:

  1. same portal + same external lead id  -> same enquiry, always;
  2. same phone + same property (slug)    -> merge;
  3. same email + same property           -> merge;
  4. same phone/email but a *different* property -> a new enquiry
     (the buyer asked about two homes; both deserve follow-up);
  5. phone matches one lead and email matches another (same property)
     -> the email-matched lead is merged into the phone-matched one
     and marked ``merged`` (conflict merge, audited).

  On merge: missing fields are filled, budget widens to the union
  range, a new message is appended with its source, ``times_seen``
  increments, earliest ``received_at`` is kept, and the linked lead's
  budget/message follow.  No live portal call is ever made.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..integrations.adapters import get_adapter
from ..integrations.adapters._portals import (
    dedupe_key, normalize_email, normalize_phone, parse_budget,
    parse_received_at,
)
from ..integrations.adapters.base import IntegrationError, NotConfigured
from ..leads import Lead
from . import PortalIntakeEvent, PortalLead
from .common import (
    RealEstateError, ValidationError, clean, emit, ensure_schema, get_row,
    iso, page, slug,
)

PORTALS = {
    "ninety_nine_acres": "99acres",
    "magicbricks": "MagicBricks",
    "housing_com": "Housing.com",
}
_SOURCE_TO_KEY = {source: key for key, source in PORTALS.items()}
_ACTIONS = {
    "ninety_nine_acres": "ninety_nine_acres_ingest_lead",
    "magicbricks": "magicbricks_ingest_lead",
    "housing_com": "housing_com_ingest_lead",
}
_PORTAL_HINTS = (
    ("ninety_nine_acres", ("99acres", "99 acres")),
    ("magicbricks", ("magicbricks", "magic bricks")),
    ("housing_com", ("housing.com", "housing")),
)


class IntakeError(RealEstateError):
    status_code = 422


def portal_key(value: Any) -> str:
    text = clean(value, 60).lower().replace(" ", "_").replace("-", "_")
    aliases = {"99acres": "ninety_nine_acres", "99_acres": "ninety_nine_acres",
               "magic_bricks": "magicbricks", "housing": "housing_com",
               "housing.com": "housing_com"}
    text = aliases.get(text, text)
    if text not in PORTALS:
        raise IntakeError("unknown portal: %s" % clean(value, 60))
    return text


def detect_portal(subject: str, sender: str, body: str = "") -> Optional[str]:
    haystack = ("%s %s" % (sender or "", subject or "")).lower()
    for key, hints in _PORTAL_HINTS:
        if any(hint in haystack for hint in hints):
            return key
    return None


# ------------------------------------------------------------- email parsing
_LABELS = {
    "name": ("name", "lead name", "customer name", "client name",
             "contact name", "buyer name"),
    "phone": ("mobile", "mobile number", "phone", "phone number",
              "contact number", "contact", "lead phone"),
    "email": ("email", "email id", "e-mail", "lead email"),
    "external_lead_id": ("lead id", "query id", "enquiry id", "inquiry id",
                         "lead reference", "reference id"),
    "property_ref": ("property", "project", "project name", "property name",
                     "interested in", "requirement for"),
    "property_type": ("property type", "category"),
    "configuration": ("configuration", "bhk"),
    "locality": ("locality", "area", "address"),
    "city": ("city",),
    "budget": ("budget", "budget range", "price"),
    "message": ("message", "remarks", "comment", "notes", "query",
                "requirement"),
}
_LABEL_TO_FIELD = {label: field for field, labels in _LABELS.items()
                   for label in labels}
_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z \-]{1,30}?)\s*[:\-]\s*(.+?)\s*$")
_EMAIL_IN_TEXT = re.compile(r"[^@\s<>]+@[^@\s<>]+\.[A-Za-z]{2,24}")
_PHONE_IN_TEXT = re.compile(r"(?:\+?91[\s\-]?|0)?[6-9]\d{9}\b")


def parse_portal_email(portal: str, subject: str, body: str,
                       sender: str = "") -> Dict[str, Any]:
    """Parse one portal lead email into the canonical lead shape.

    Labelled lines (``Mobile: ...``) win; bare phone/email found in the
    body are fallbacks.  ``portal='auto'`` detects from sender/subject.
    """
    if clean(portal, 60).lower() == "auto":
        detected = detect_portal(subject, sender, body)
        if detected is None:
            raise IntakeError("could not detect portal from sender/subject")
        key = detected
    else:
        key = portal_key(portal)
    fields: Dict[str, str] = {}
    for line in (body or "").splitlines():
        match = _LINE.match(line)
        if not match:
            continue
        field = _LABEL_TO_FIELD.get(match.group(1).strip().lower())
        if field and field not in fields:
            fields[field] = match.group(2).strip()
    phone = normalize_phone(fields.get("phone"))
    if phone is None:
        found = _PHONE_IN_TEXT.search(body or "")
        phone = normalize_phone(found.group(0)) if found else None
    email = normalize_email(fields.get("email"))
    if email is None:
        for candidate in _EMAIL_IN_TEXT.findall(body or ""):
            # Never mistake the portal's own sender address for the buyer.
            if candidate.lower() not in (sender or "").lower():
                email = normalize_email(candidate)
                if email:
                    break
    external = clean(fields.get("external_lead_id"), 128) or None
    if phone is None and email is None and external is None:
        raise IntakeError("%s: email has no contactable lead" % key)
    budget_min, budget_max = parse_budget(fields.get("budget"))
    property_ref = clean(fields.get("property_ref"), 300) or None
    key_value, basis = dedupe_key(PORTALS[key], phone, email, external,
                                  property_ref)
    return {
        "source": PORTALS[key], "external_lead_id": external,
        "name": clean(fields.get("name"), 200) or None,
        "phone": phone, "email": email, "property_ref": property_ref,
        "property_type": clean(fields.get("property_type"), 80) or None,
        "configuration": clean(fields.get("configuration"), 80) or None,
        "locality": clean(fields.get("locality"), 160) or None,
        "city": clean(fields.get("city"), 120) or None,
        "budget_min": budget_min, "budget_max": budget_max,
        "message": clean(fields.get("message"), 1000) or None,
        "received_at": parse_received_at(None),
        "dedupe_key": key_value, "dedupe_basis": basis,
    }


# ------------------------------------------------------------------- storage
def portal_lead_dict(row: PortalLead) -> Dict[str, Any]:
    return {"id": row.id, "tenant_id": row.tenant_id, "source": row.source,
            "channel": row.channel, "external_lead_id": row.external_lead_id,
            "name": row.name, "phone": row.phone, "email": row.email,
            "property_ref": row.property_ref,
            "property_type": row.property_type,
            "configuration": row.configuration, "locality": row.locality,
            "city": row.city, "budget_min": row.budget_min,
            "budget_max": row.budget_max, "message": row.message,
            "dedupe_key": row.dedupe_key, "dedupe_basis": row.dedupe_basis,
            "status": row.status, "merged_into_id": row.merged_into_id,
            "lead_id": row.lead_id, "times_seen": row.times_seen,
            "received_at": row.received_at, "last_seen_at": row.last_seen_at,
            "created_at": iso(row.created_at), "updated_at": iso(row.updated_at)}


def _same_property(existing: PortalLead, incoming: Dict[str, Any]) -> bool:
    left, right = slug(existing.property_ref), slug(incoming.get("property_ref"))
    return not left or not right or left == right


def _candidates(db: Session, tenant_id: int,
                incoming: Dict[str, Any]) -> Tuple[Optional[PortalLead],
                                                     Optional[PortalLead],
                                                     Optional[PortalLead]]:
    """(by external id, by phone, by email) active matches, if any."""
    base = select(PortalLead).where(PortalLead.tenant_id == tenant_id,
                                    PortalLead.status == "new")
    by_external = by_phone = by_email = None
    if incoming.get("external_lead_id"):
        by_external = db.scalar(base.where(
            PortalLead.source == incoming["source"],
            PortalLead.external_lead_id == incoming["external_lead_id"]))
    if incoming.get("phone"):
        for row in db.scalars(base.where(
                PortalLead.phone == incoming["phone"])
                .order_by(PortalLead.id)).all():
            if _same_property(row, incoming):
                by_phone = row
                break
    if incoming.get("email"):
        for row in db.scalars(base.where(
                PortalLead.email == incoming["email"])
                .order_by(PortalLead.id)).all():
            if _same_property(row, incoming):
                by_email = row
                break
    return by_external, by_phone, by_email


def _merge_into(db: Session, primary: PortalLead,
                incoming: Dict[str, Any]) -> None:
    for field in ("name", "phone", "email", "property_ref", "property_type",
                  "configuration", "locality", "city", "external_lead_id"):
        if not getattr(primary, field) and incoming.get(field):
            setattr(primary, field, incoming[field])
    mins = [v for v in (primary.budget_min, incoming.get("budget_min")) if v]
    maxs = [v for v in (primary.budget_max, incoming.get("budget_max")) if v]
    primary.budget_min = min(mins) if mins else None
    primary.budget_max = max(maxs) if maxs else None
    message = incoming.get("message")
    if message and message not in (primary.message or ""):
        tagged = "[%s] %s" % (incoming["source"], message)
        primary.message = ((primary.message + "\n") if primary.message
                           else "") + tagged
        primary.message = primary.message[:4000]
    primary.times_seen += 1
    if incoming.get("received_at"):
        primary.last_seen_at = incoming["received_at"]
        if not primary.received_at or \
                incoming["received_at"] < primary.received_at:
            primary.received_at = incoming["received_at"]
    _sync_linked_lead(db, primary)


def _sync_linked_lead(db: Session, row: PortalLead) -> None:
    if not row.lead_id:
        return
    lead = db.scalar(select(Lead).where(Lead.id == row.lead_id,
                                        Lead.tenant_id == row.tenant_id))
    if lead is None:
        return
    if row.budget_max:
        lead.budget = row.budget_max
    if row.message:
        lead.message = row.message[:4000]
    if row.name and lead.name in ("", "Portal lead"):
        lead.name = row.name


def _create_lead(db: Session, tenant_id: int, incoming: Dict[str, Any]) -> Lead:
    phone_digits = re.sub(r"\D", "", incoming.get("phone") or "")
    lead = Lead(tenant_id=tenant_id,
                name=incoming.get("name") or "Portal lead",
                phone=phone_digits, source=incoming["source"],
                message=(incoming.get("message") or "")[:4000],
                budget=incoming.get("budget_max"))
    db.add(lead)
    db.flush()
    return lead


def store_portal_lead(db: Session, tenant_id: int, incoming: Dict[str, Any],
                      channel: str) -> Tuple[PortalLead, bool]:
    """Store one canonical lead with dedupe/merge.  Returns
    (row, duplicate) where duplicate means it merged into an existing
    enquiry instead of creating a new one."""
    ensure_schema(db)
    if incoming.get("source") not in _SOURCE_TO_KEY:
        raise IntakeError("unknown portal source")
    by_external, by_phone, by_email = _candidates(db, tenant_id, incoming)
    primary = by_external or by_phone or by_email
    basis = ("external_id" if by_external else
             "phone" if by_phone else
             "email" if by_email else incoming.get("dedupe_basis", ""))
    if primary is None:
        lead = _create_lead(db, tenant_id, incoming)
        row = PortalLead(
            tenant_id=tenant_id, source=incoming["source"], channel=channel,
            external_lead_id=incoming.get("external_lead_id"),
            name=incoming.get("name"), phone=incoming.get("phone"),
            email=incoming.get("email"),
            property_ref=incoming.get("property_ref"),
            property_type=incoming.get("property_type"),
            configuration=incoming.get("configuration"),
            locality=incoming.get("locality"), city=incoming.get("city"),
            budget_min=incoming.get("budget_min"),
            budget_max=incoming.get("budget_max"),
            message=incoming.get("message"),
            dedupe_key=incoming["dedupe_key"],
            dedupe_basis=incoming.get("dedupe_basis", ""),
            status="new", lead_id=lead.id, times_seen=1,
            received_at=incoming.get("received_at", ""),
            last_seen_at=incoming.get("received_at", ""))
        db.add(row)
        db.flush()
        action, duplicate, note = "created", False, ""
    else:
        row = primary
        _merge_into(db, row, incoming)
        action, duplicate, note = "merged", True, ""
        # Conflict: phone and email pointed at two different enquiries.
        other = by_email if (by_phone and by_email
                             and by_email.id != by_phone.id) else None
        if other is not None and row.id != other.id:
            _merge_into(db, row, {
                "source": other.source, "name": other.name,
                "phone": other.phone, "email": other.email,
                "property_ref": other.property_ref,
                "property_type": other.property_type,
                "configuration": other.configuration,
                "locality": other.locality, "city": other.city,
                "budget_min": other.budget_min,
                "budget_max": other.budget_max,
                "message": other.message,
                "external_lead_id": other.external_lead_id,
                "received_at": other.received_at})
            row.times_seen += other.times_seen - 1
            other.status = "merged"
            other.merged_into_id = row.id
            action = "conflict_merged"
            note = "lead #%d merged into #%d" % (other.id, row.id)
        db.flush()
    db.add(PortalIntakeEvent(
        tenant_id=tenant_id, portal_lead_id=row.id,
        source=incoming["source"], channel=channel,
        external_lead_id=incoming.get("external_lead_id"), action=action,
        dedupe_basis=basis, note=note,
        received_at=incoming.get("received_at", "")))
    emit(db, tenant_id, "realestate.portal_lead." + action,
         "portal_lead:%d" % row.id,
         {"source": incoming["source"], "channel": channel,
          "duplicate": duplicate})
    db.commit()
    return row, duplicate


def ingest_webhook(db: Session, tenant_id: int, portal: str,
                   fields: Dict[str, Any]) -> Tuple[PortalLead, bool]:
    """Verify + map via the #135 adapter, then store with dedupe.

    The token is the portal's shared webhook token (env-configured per
    portal, as in #135); tenant resolution is the caller's job -- the
    route resolves it from the authenticated user, so a public
    unauthenticated webhook endpoint still needs a tenant-mapping
    decision before it can be exposed.
    """
    key = portal_key(portal)
    adapter = get_adapter(key)
    params: Dict[str, Any] = {"token": fields.get("token")}
    for name in ("payload", "query", "received_at"):
        if fields.get(name) is not None:
            params[name] = fields[name]
    try:
        result = adapter.execute(_ACTIONS[key], params)
    except NotConfigured:
        error = IntakeError("%s webhook is not configured" % key)
        error.status_code = 503
        raise error from None
    except IntegrationError as exc:
        raise IntakeError(str(exc)) from None
    return store_portal_lead(db, tenant_id, dict(result.raw), "webhook")


def ingest_email(db: Session, tenant_id: int, portal: str,
                 fields: Dict[str, Any]) -> Tuple[PortalLead, bool]:
    incoming = parse_portal_email(
        portal, clean(fields.get("subject"), 500),
        fields.get("body") if isinstance(fields.get("body"), str) else "",
        clean(fields.get("sender"), 320))
    if fields.get("received_at"):
        incoming["received_at"] = parse_received_at(
            None, fields["received_at"])
    return store_portal_lead(db, tenant_id, incoming, "email")


def get_portal_lead(db: Session, tenant_id: int,
                    portal_lead_id: int) -> PortalLead:
    ensure_schema(db)
    return get_row(db, PortalLead, tenant_id, portal_lead_id, "portal lead")


def list_portal_leads(db: Session, tenant_id: int, *,
                      source: Optional[str] = None,
                      status: Optional[str] = "new",
                      limit: int = 50, offset: int = 0
                      ) -> Tuple[List[PortalLead], int]:
    ensure_schema(db)
    limit, offset = page(limit, offset)
    stmt = select(PortalLead).where(PortalLead.tenant_id == tenant_id)
    if source:
        stmt = stmt.where(PortalLead.source == PORTALS[portal_key(source)])
    if status:
        if status not in ("new", "merged"):
            raise ValidationError("unknown portal lead status")
        stmt = stmt.where(PortalLead.status == status)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(stmt.order_by(PortalLead.id.desc())
                      .limit(limit).offset(offset)).all()
    return list(rows), total


def list_intake_events(db: Session, tenant_id: int,
                       portal_lead_id: int) -> List[PortalIntakeEvent]:
    ensure_schema(db)
    get_row(db, PortalLead, tenant_id, portal_lead_id, "portal lead")
    return list(db.scalars(select(PortalIntakeEvent).where(
        PortalIntakeEvent.tenant_id == tenant_id,
        PortalIntakeEvent.portal_lead_id == portal_lead_id)
        .order_by(PortalIntakeEvent.id)).all())


def intake_event_dict(row: PortalIntakeEvent) -> Dict[str, Any]:
    return {"id": row.id, "portal_lead_id": row.portal_lead_id,
            "source": row.source, "channel": row.channel,
            "external_lead_id": row.external_lead_id, "action": row.action,
            "dedupe_basis": row.dedupe_basis, "note": row.note,
            "received_at": row.received_at, "created_at": iso(row.created_at)}
