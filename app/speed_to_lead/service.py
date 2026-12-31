"""Speed-to-lead service: the chain, queue-only and approval-gated.

Reuses what is merged: portal intake/dedupe (#191), partner
distribution (#191), follow-up tasks, site visits, lead status
pipeline, nurturing graph interface (#182).  Adds only the chain row,
its queue items, and the dashboard view-model.  Nothing is sent,
called or emailed; approving an item marks it ready for an adapter
that does not live in this package (Vapi/Exotel/WhatsApp = Instinct).
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Protocol, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..followup import FollowUpTask
from ..followup.service import create_followup
from ..leads import Lead
from ..leads.status import can_move, set_status
from ..models import AuditEvent, EventOutbox, Tenant
from ..presales_nurturing.planner import NurtureGraph
from ..properties import PropertyListing
from ..properties.schema import ensure_tables
from ..realestate import partners, portal_intake
from ..realestate.common import (
    RealEstateError, ValidationError, ensure_schema as ensure_re_schema,
)
from ..visits import SiteVisit
from ..visits.service import book_visit, ensure_tables as ensure_visit_tables
from . import ATTEMPT_OUTCOMES, QUEUE_KINDS, QueueItem, SpeedLead

SLA_MINUTES = {"hot": 5, "warm": 15, "cold": 60}
MAX_VOICE_ATTEMPTS = 3
JEV_CAP = 10  # optional Jev scorer may add at most this many points
_PORTAL_SOURCES = {"99acres": "99acres", "magicbricks": "MagicBricks",
                   "housing.com": "Housing.com", "housing": "Housing.com"}
_INTENT_WORDS = ("visit", "site visit", "booking", "book", "urgent",
                 "jaldi", "turant", "ready to move", "possession",
                 "price", "rate", "loan", "emi")
_HINGLISH_WORDS = ("chahiye", "bhai", "jaldi", "ghar", "flat", "rate",
                   "batao", "kya", "hai", "mein")


class SpeedLeadError(RealEstateError):
    status_code = 422


class NotFoundError(SpeedLeadError):
    status_code = 404


# ------------------------------------------------------- adapter interface
class VoiceCallAdapter(Protocol):
    """Interface Instinct's Vapi/Exotel adapters plug into.

    ``enqueue`` receives an *approved* queue item dict and returns a
    provider reference.  This package ships no implementation and
    never places a call.
    """

    name: str

    def enqueue(self, item: Dict[str, Any]) -> Dict[str, Any]:
        ...


def voice_adapter_status(name: str = "") -> Dict[str, Any]:
    """Honest status: adapters are Instinct's, not built here."""
    return {"adapter": (name or "voice").strip().lower() or "voice",
            "status": "not_connected",
            "reason": "vapi_exotel_adapters_are_instinct_scope"}


def ensure_schema(db: Session) -> None:
    ensure_re_schema(db)
    ensure_visit_tables(db.get_bind())
    ensure_tables(db.get_bind(), [
        Tenant.__table__, Lead.__table__, PropertyListing.__table__,
        SiteVisit.__table__, FollowUpTask.__table__,
        AuditEvent.__table__, EventOutbox.__table__,
        SpeedLead.__table__, QueueItem.__table__])


def _now(value: Optional[datetime]) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def _digits(value: Any) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    return digits[-10:] if len(digits) > 10 else digits


def _emit(db: Session, tenant_id: int, action: str, target: str,
          meta: Dict[str, Any]) -> None:
    db.add(AuditEvent(tenant_id=tenant_id, action=action, target=target,
                      meta=json.dumps({"kind": action, "payload": meta})))
    db.add(EventOutbox(tenant_id=tenant_id, kind=action,
                       payload=json.dumps(meta)))


# ------------------------------------------------------------- enrich/score
def enrich(payload: Dict[str, Any],
           gemini_enricher: Optional[Callable] = None) -> Dict[str, Any]:
    """Deterministic enrichment; optional injected Gemini enricher
    (caller-owned key/client) may add fields, never required."""
    message = str(payload.get("message") or "")
    lowered = message.lower()
    budget = payload.get("budget_max") or payload.get("budget")
    if any("\u0900" <= ch <= "\u097f" for ch in message):
        language = "hindi"
    elif any(word in lowered for word in _HINGLISH_WORDS):
        language = "hinglish"
    else:
        language = "english"
    result = {
        "language": language,
        "intent_signals": [w for w in _INTENT_WORDS if w in lowered],
        "budget": int(budget) if isinstance(budget, int) else None,
        "budget_band": ("premium" if isinstance(budget, int)
                        and budget >= 15000000 else
                        "mid" if isinstance(budget, int)
                        and budget >= 5000000 else
                        "value" if isinstance(budget, int) else "unknown"),
        "city": str(payload.get("city") or ""),
        "locality": str(payload.get("locality") or ""),
        "configuration": str(payload.get("configuration") or ""),
        "property_ref": str(payload.get("property_ref") or ""),
        "phone_valid": len(_digits(payload.get("phone"))) == 10,
        "source": str(payload.get("source") or "webhook"),
        "enrichment_source": "deterministic",
    }
    if gemini_enricher is not None:
        extra = gemini_enricher(dict(payload)) or {}
        if isinstance(extra, dict):
            result.update({k: v for k, v in extra.items()
                           if k not in result})
            result["enrichment_source"] = "deterministic+gemini"
    return result


def score(enrichment: Dict[str, Any],
          jev_scorer: Optional[Callable] = None) -> Tuple[int, str, List[str]]:
    points, reasons = 0, []
    if enrichment["phone_valid"]:
        points += 25
        reasons.append("valid_phone:+25")
    if enrichment["budget"]:
        points += 25
        reasons.append("budget_known:+25")
    if enrichment["locality"] or enrichment["city"]:
        points += 15
        reasons.append("location_known:+15")
    if enrichment["configuration"] or enrichment["property_ref"]:
        points += 15
        reasons.append("requirement_specific:+15")
    signals = enrichment["intent_signals"]
    if signals:
        add = min(20, 10 * len(signals))
        points += add
        reasons.append("intent_signals:%s:+%d" % (",".join(signals), add))
    if jev_scorer is not None:
        try:
            jev = int(jev_scorer(dict(enrichment)) or 0)
        except Exception:  # noqa: BLE001 - optional scorer must not break intake
            jev = 0
        jev = max(0, min(JEV_CAP, jev))
        if jev:
            points += jev
            reasons.append("jev_capped:+%d" % jev)
    points = min(100, points)
    band = "hot" if points >= 70 else "warm" if points >= 40 else "cold"
    return points, band, reasons


# ------------------------------------------------------------------- queue
def _queue(db: Session, tenant_id: int, chain: SpeedLead, kind: str,
           dedupe_suffix: str, payload: Dict[str, Any],
           due_at: Optional[datetime] = None,
           attempt_no: int = 1) -> QueueItem:
    if kind not in QUEUE_KINDS:
        raise ValidationError("unknown queue kind: %s" % kind)
    key = "stl:%d:%s" % (chain.id, dedupe_suffix)
    existing = db.scalar(select(QueueItem).where(
        QueueItem.tenant_id == tenant_id, QueueItem.dedupe_key == key))
    if existing is not None:
        return existing
    channel = {"whatsapp_agent": "whatsapp", "whatsapp_fallback": "whatsapp",
               "voice_call": "call", "reminder": "whatsapp",
               "follow_up": "whatsapp", "calendar_hold": "calendar",
               "crm_writeback": "crm"}[kind]
    item = QueueItem(
        tenant_id=tenant_id, speed_lead_id=chain.id, kind=kind,
        channel=channel, status="pending_approval",
        approval_status="pending", send_mode="queued_only",
        adapter_status="not_connected", dedupe_key=key,
        attempt_no=attempt_no, payload=json.dumps(payload),
        due_at=due_at)
    db.add(item)
    db.flush()
    return item


def item_dict(row: QueueItem) -> Dict[str, Any]:
    return {"id": row.id, "speed_lead_id": row.speed_lead_id,
            "kind": row.kind, "channel": row.channel,
            "status": row.status, "approval_status": row.approval_status,
            "send_mode": row.send_mode,
            "adapter_status": row.adapter_status,
            "attempt_no": row.attempt_no,
            "payload": json.loads(row.payload or "{}"),
            "outcome": row.outcome or None, "due_at": _iso(row.due_at),
            "attempted_at": _iso(row.attempted_at),
            "decided_by": row.decided_by or None}


def chain_dict(db: Session, row: SpeedLead) -> Dict[str, Any]:
    items = db.scalars(select(QueueItem).where(
        QueueItem.tenant_id == row.tenant_id,
        QueueItem.speed_lead_id == row.id)
        .order_by(QueueItem.id)).all()
    return {"id": row.id, "tenant_id": row.tenant_id,
            "lead_id": row.lead_id, "portal_lead_id": row.portal_lead_id,
            "source": row.source, "status": row.status,
            "score": row.score, "band": row.band,
            "score_reasons": json.loads(row.score_reasons or "[]"),
            "enrichment": json.loads(row.enrichment or "{}"),
            "routing": json.loads(row.routing or "{}"),
            "sla_due_at": _iso(row.sla_due_at),
            "first_attempt_at": _iso(row.first_attempt_at),
            "times_seen": row.times_seen,
            "queue": [item_dict(item) for item in items]}


def _get_chain(db: Session, tenant_id: int, chain_id: int) -> SpeedLead:
    row = db.scalar(select(SpeedLead).where(
        SpeedLead.id == chain_id, SpeedLead.tenant_id == tenant_id))
    if row is None:
        raise NotFoundError("speed lead not found")
    return row


def _get_item(db: Session, tenant_id: int, item_id: int) -> QueueItem:
    row = db.scalar(select(QueueItem).where(
        QueueItem.id == item_id, QueueItem.tenant_id == tenant_id))
    if row is None:
        raise NotFoundError("queue item not found")
    return row


# ------------------------------------------------------------------ intake
def _resolve_lead(db: Session, tenant_id: int,
                  payload: Dict[str, Any]) -> Tuple[Lead, Optional[int], bool]:
    """Portal sources reuse #191 dedupe/merge; other webhook sources
    dedupe on the tenant's existing lead phone."""
    source_key = str(payload.get("source") or "").strip().lower()
    if source_key in _PORTAL_SOURCES:
        incoming = {
            "source": _PORTAL_SOURCES[source_key], "channel": "webhook",
            "external_lead_id": payload.get("external_lead_id"),
            "name": payload.get("name"), "phone": _digits(payload.get("phone")),
            "email": payload.get("email"),
            "property_ref": payload.get("property_ref"),
            "property_type": payload.get("property_type"),
            "configuration": payload.get("configuration"),
            "locality": payload.get("locality"),
            "city": payload.get("city"),
            "budget_min": payload.get("budget_min"),
            "budget_max": payload.get("budget_max") or payload.get("budget"),
            "message": payload.get("message"),
            "dedupe_key": hashlib.sha256(
                ("%s|%s|%s" % (source_key, payload.get("external_lead_id"),
                                _digits(payload.get("phone"))))
                .encode()).hexdigest(),
            "dedupe_basis": "external_id" if payload.get("external_lead_id")
            else "phone",
            "received_at": str(payload.get("received_at") or ""),
        }
        portal_row, duplicate = portal_intake.store_portal_lead(
            db, tenant_id, incoming, "webhook")
        lead = db.scalar(select(Lead).where(
            Lead.id == portal_row.lead_id, Lead.tenant_id == tenant_id))
        return lead, portal_row.id, duplicate
    phone = _digits(payload.get("phone"))
    lead = db.scalar(select(Lead).where(
        Lead.tenant_id == tenant_id, Lead.phone == phone)
        .order_by(Lead.id)) if phone else None
    if lead is not None:
        return lead, None, True
    lead = Lead(tenant_id=tenant_id,
                name=str(payload.get("name") or "Webhook lead")[:200],
                phone=phone, source=str(payload.get("source") or "webhook"),
                message=str(payload.get("message") or "")[:4000],
                budget=payload.get("budget_max") or payload.get("budget"))
    db.add(lead)
    db.flush()
    return lead, None, False


def _route(db: Session, tenant_id: int, lead: Lead,
           enrichment: Dict[str, Any]) -> Dict[str, Any]:
    try:
        assignment = partners.distribute_lead(db, tenant_id, {
            "lead_id": lead.id, "city": enrichment["city"],
            "locality": enrichment["locality"]})
    except ValidationError as exc:
        return {"assignee_kind": "sales_queue", "partner_id": None,
                "reason": str(exc)}
    return {"assignee_kind": "channel_partner",
            "partner_id": assignment.partner_id,
            "assignment_id": assignment.id, "rule": assignment.rule,
            "reason": assignment.reason}


def build_chain_graph() -> Any:
    """enrich -> score -> route_plan on the #182 graph interface."""
    def enrich_node(state: Dict[str, Any]) -> Dict[str, Any]:
        return {"enrichment": enrich(state["payload"],
                                     state.get("gemini_enricher"))}

    def score_node(state: Dict[str, Any]) -> Dict[str, Any]:
        points, band, reasons = score(state["enrichment"],
                                      state.get("jev_scorer"))
        return {"score": points, "band": band, "score_reasons": reasons}

    def queue_plan_node(state: Dict[str, Any]) -> Dict[str, Any]:
        return {"queue_plan": ["whatsapp_agent", "voice_call",
                               "crm_writeback"],
                "send_mode": "queued_only",
                "approval_status": "pending"}

    graph = NurtureGraph()
    graph.add_node("enrich", enrich_node)
    graph.add_node("score", score_node)
    graph.add_node("queue_plan", queue_plan_node)
    graph.set_entry_point("enrich")
    graph.add_edge("enrich", "score")
    graph.add_edge("score", "queue_plan")
    graph.add_edge("queue_plan", None)
    return graph.compile()


def intake_lead(db: Session, tenant_id: int, payload: Dict[str, Any],
                now: Optional[datetime] = None,
                jev_scorer: Optional[Callable] = None,
                gemini_enricher: Optional[Callable] = None
                ) -> Tuple[SpeedLead, bool]:
    """Full chain start.  Returns (chain, duplicate).  Idempotent:
    re-delivery of the same lead returns the existing chain and
    queues nothing twice."""
    ensure_schema(db)
    if not isinstance(payload, dict) or not _digits(payload.get("phone")):
        raise ValidationError("phone is required for speed-to-lead intake")
    moment = _now(now)
    lead, portal_lead_id, _dup = _resolve_lead(db, tenant_id, payload)
    existing = db.scalar(select(SpeedLead).where(
        SpeedLead.tenant_id == tenant_id, SpeedLead.lead_id == lead.id))
    if existing is not None:
        existing.times_seen += 1
        db.commit()
        return existing, True
    state = build_chain_graph().invoke({
        "payload": payload, "jev_scorer": jev_scorer,
        "gemini_enricher": gemini_enricher})
    enrichment, band = state["enrichment"], state["band"]
    chain = SpeedLead(
        tenant_id=tenant_id, lead_id=lead.id,
        portal_lead_id=portal_lead_id,
        source=str(payload.get("source") or "webhook"),
        dedupe_key=hashlib.sha256(
            ("stl|%d|%d" % (tenant_id, lead.id)).encode()).hexdigest(),
        enrichment=json.dumps(enrichment), score=state["score"],
        band=band, score_reasons=json.dumps(state["score_reasons"]),
        routing="{}", status="queued",
        sla_due_at=moment + timedelta(minutes=SLA_MINUTES[band]))
    db.add(chain)
    db.flush()
    chain.routing = json.dumps(_route(db, tenant_id, lead, enrichment))
    base = {"lead_id": lead.id, "language": enrichment["language"],
            "band": band, "score": state["score"]}
    _queue(db, tenant_id, chain, "whatsapp_agent", "whatsapp_agent:1",
           dict(base, template_key="stl_welcome_options"),
           due_at=chain.sla_due_at)
    _queue(db, tenant_id, chain, "voice_call", "voice_call:1",
           dict(base, adapter="vapi_or_exotel",
                adapter_status="not_connected"),
           due_at=chain.sla_due_at)
    _queue(db, tenant_id, chain, "crm_writeback", "crm:intake",
           {"event": "lead_intake", "lead_id": lead.id,
            "score": state["score"], "band": band,
            "crm_status": "not_connected"})
    _emit(db, tenant_id, "speed_to_lead.intake", "stl_lead:%d" % chain.id,
          {"lead_id": lead.id, "band": band, "score": state["score"]})
    db.commit()
    return chain, False


# ------------------------------------------------------------- decide/attempt
def decide_item(db: Session, tenant_id: int, item_id: int, decision: str,
                decided_by: str = "") -> QueueItem:
    """Approve/reject a queued item.  Approval never sends: the item
    becomes ready for its (not-yet-connected) adapter/human."""
    ensure_schema(db)
    item = _get_item(db, tenant_id, item_id)
    decision = (decision or "").strip().lower()
    if decision not in ("approve", "reject"):
        raise ValidationError("decision must be approve or reject")
    if item.status != "pending_approval":
        raise ValidationError("queue item is already %s" % item.status)
    item.status = "approved" if decision == "approve" else "rejected"
    item.approval_status = item.status
    item.decided_by = (decided_by or "")[:200]
    item.decided_at = datetime.now(timezone.utc)
    _emit(db, tenant_id, "speed_to_lead." + item.status,
          "stl_queue:%d" % item.id, {"kind": item.kind})
    db.commit()
    return item


def _advance_lead(db: Session, lead: Lead, target: str) -> None:
    path = ["new", "contacted", "qualified", "visit_booked",
            "negotiation", "won"]
    if target == "lost":
        if can_move(lead.status or "new", "lost"):
            set_status(db, lead, "lost")
        return
    while (lead.status or "new") != target:
        current = lead.status or "new"
        if current not in path or path.index(current) >= path.index(target):
            return
        nxt = path[path.index(current) + 1]
        if not can_move(current, nxt):
            return
        set_status(db, lead, nxt)


def _followup(db: Session, tenant_id: int, chain: SpeedLead,
              due_at: datetime, title: str, suffix: str,
              visit_id: Optional[int] = None) -> None:
    create_followup(db, tenant_id, lead_id=chain.lead_id, due_at=due_at,
                    visit_id=visit_id, title=title, channel="whatsapp",
                    idempotency_key="stl:%d:%s" % (chain.id, suffix))


def record_attempt(db: Session, tenant_id: int, item_id: int,
                   outcome: str, note: str = "",
                   now: Optional[datetime] = None) -> QueueItem:
    """Attempt log + branch.  Only an approved call/WhatsApp item can
    record an attempt (the attempt itself happens outside this
    package -- human or Instinct's adapter)."""
    ensure_schema(db)
    item = _get_item(db, tenant_id, item_id)
    outcome = (outcome or "").strip().lower()
    if outcome not in ATTEMPT_OUTCOMES:
        raise ValidationError("unknown attempt outcome: %s" % outcome)
    if item.kind not in ("voice_call", "whatsapp_agent",
                         "whatsapp_fallback"):
        raise ValidationError("attempts apply to call/WhatsApp items")
    if item.status != "approved":
        raise ValidationError(
            "attempt requires an approved item (status is %s)" % item.status)
    moment = _now(now)
    chain = _get_chain(db, tenant_id, item.speed_lead_id)
    lead = db.scalar(select(Lead).where(
        Lead.id == chain.lead_id, Lead.tenant_id == tenant_id))
    item.status = "done"
    item.outcome = outcome
    item.attempted_at = moment
    payload = json.loads(item.payload or "{}")
    payload["attempt_log"] = {"outcome": outcome, "note": note[:500],
                              "at": moment.isoformat()}
    item.payload = json.dumps(payload)
    if chain.first_attempt_at is None:
        chain.first_attempt_at = moment
    if outcome in ("no_answer", "busy"):
        chain.status = "attempting"
        if item.kind == "voice_call":
            _queue(db, tenant_id, chain, "whatsapp_fallback",
                   "whatsapp_fallback:%d" % item.attempt_no,
                   {"lead_id": chain.lead_id, "reason": outcome,
                    "template_key": "stl_missed_call_options"},
                   due_at=moment + timedelta(minutes=5),
                   attempt_no=item.attempt_no)
            if item.attempt_no < MAX_VOICE_ATTEMPTS:
                _queue(db, tenant_id, chain, "voice_call",
                       "voice_call:%d" % (item.attempt_no + 1),
                       {"lead_id": chain.lead_id,
                        "adapter": "vapi_or_exotel",
                        "adapter_status": "not_connected"},
                       due_at=moment + timedelta(hours=2),
                       attempt_no=item.attempt_no + 1)
        _followup(db, tenant_id, chain, moment + timedelta(hours=4),
                  "Speed-to-lead retry after %s" % outcome,
                  "retry:%s:%d" % (item.kind, item.attempt_no))
    elif outcome in ("connected", "interested", "visit_booked"):
        chain.status = ("visit_booked" if outcome == "visit_booked"
                        else "contacted")
        if lead is not None:
            _advance_lead(db, lead, "contacted")
        _followup(db, tenant_id, chain, moment + timedelta(days=1),
                  "Speed-to-lead follow-up after %s" % outcome,
                  "contacted:%d" % item.id)
    elif outcome in ("opted_out", "wrong_number"):
        chain.status = ("closed_opted_out" if outcome == "opted_out"
                        else "closed_wrong_number")
        for pending in db.scalars(select(QueueItem).where(
                QueueItem.tenant_id == tenant_id,
                QueueItem.speed_lead_id == chain.id,
                QueueItem.status.in_(("pending_approval", "approved")))):
            if pending.id != item.id:
                pending.status = "cancelled"
        if outcome == "opted_out" and lead is not None:
            _advance_lead(db, lead, "lost")
    _queue(db, tenant_id, chain, "crm_writeback",
           "crm:attempt:%d" % item.id,
           {"event": "attempt", "lead_id": chain.lead_id,
            "kind": item.kind, "outcome": outcome,
            "crm_status": "not_connected"})
    _emit(db, tenant_id, "speed_to_lead.attempt",
          "stl_lead:%d" % chain.id,
          {"kind": item.kind, "outcome": outcome})
    db.commit()
    return item


def book_site_visit(db: Session, tenant_id: int, chain_id: int,
                    property_id: int, slot_at: datetime,
                    now: Optional[datetime] = None) -> Dict[str, Any]:
    """Site visit + calendar hold + reminders (all queued) + CRM."""
    ensure_schema(db)
    chain = _get_chain(db, tenant_id, chain_id)
    if chain.status.startswith("closed_"):
        raise ValidationError("chain is %s" % chain.status)
    visit = book_visit(db, tenant_id, chain.lead_id, property_id, slot_at)
    lead = db.scalar(select(Lead).where(
        Lead.id == chain.lead_id, Lead.tenant_id == tenant_id))
    if lead is not None:
        _advance_lead(db, lead, "visit_booked")
    chain.status = "visit_booked"
    slot = _now(slot_at)
    _queue(db, tenant_id, chain, "calendar_hold",
           "calendar_hold:%d" % visit.id,
           {"visit_id": visit.id, "slot_at": slot.isoformat(),
            "calendar_status": "not_connected"}, due_at=slot)
    for label, delta in (("1d", timedelta(days=1)),
                         ("2h", timedelta(hours=2))):
        _queue(db, tenant_id, chain, "reminder",
               "reminder:%d:%s" % (visit.id, label),
               {"visit_id": visit.id, "slot_at": slot.isoformat(),
                "template_key": "stl_visit_reminder_%s" % label},
               due_at=slot - delta)
    _queue(db, tenant_id, chain, "crm_writeback",
           "crm:visit:%d" % visit.id,
           {"event": "site_visit_booked", "lead_id": chain.lead_id,
            "visit_id": visit.id, "crm_status": "not_connected"})
    _followup(db, tenant_id, chain, slot, "Site visit reminder follow-up",
              "visit:%d" % visit.id, visit_id=visit.id)
    db.commit()
    return {"chain": chain_dict(db, chain), "visit_id": visit.id,
            "slot_at": slot.isoformat()}


# ---------------------------------------------------------------- dashboard
def _by(db: Session, tenant_id: int, model: Any,
        column: Any) -> Dict[str, int]:
    rows = db.execute(select(column, func.count())
                      .where(model.tenant_id == tenant_id)
                      .group_by(column)).all()
    return {str(key): int(total) for key, total in rows}


def dashboard(db: Session, tenant_id: int) -> Dict[str, Any]:
    """Sales dashboard view-model from stored chain/queue rows only."""
    ensure_schema(db)
    chains = db.scalars(select(SpeedLead).where(
        SpeedLead.tenant_id == tenant_id)).all()
    attempted = [c for c in chains if c.first_attempt_at and c.created_at]
    seconds = []
    within = 0
    for chain in attempted:
        created = _now(chain.created_at)
        first = _now(chain.first_attempt_at)
        seconds.append((first - created).total_seconds())
        if chain.sla_due_at and first <= _now(chain.sla_due_at):
            within += 1
    queue = _by(db, tenant_id, QueueItem, QueueItem.status)
    kinds = _by(db, tenant_id, QueueItem, QueueItem.kind)
    return {
        "total_leads": len(chains),
        "by_status": _by(db, tenant_id, SpeedLead, SpeedLead.status),
        "by_band": _by(db, tenant_id, SpeedLead, SpeedLead.band),
        "by_source": _by(db, tenant_id, SpeedLead, SpeedLead.source),
        "queue_by_status": queue, "queue_by_kind": kinds,
        "pending_approval": queue.get("pending_approval", 0),
        "crm_writeback_pending": int(db.scalar(
            select(func.count()).select_from(QueueItem).where(
                QueueItem.tenant_id == tenant_id,
                QueueItem.kind == "crm_writeback",
                QueueItem.status == "pending_approval")) or 0),
        "visits_booked": sum(1 for c in chains
                             if c.status == "visit_booked"),
        "speed_to_lead": {
            "attempted": len(attempted),
            "avg_seconds_to_first_attempt": (
                round(sum(seconds) / len(seconds), 1) if seconds else None),
            "within_sla_rate": (
                round(within / len(attempted), 4) if attempted else None),
            "empty_reason": None if attempted else "no_attempts_yet"},
        "adapters": {"voice": voice_adapter_status("vapi/exotel"),
                     "whatsapp": {"status": "not_connected"},
                     "crm": {"status": "not_connected"},
                     "calendar": {"status": "not_connected"}},
        "send_mode": "queued_only",
    }
