"""Presales service: enrichment/scoring/routing/reminders (P3 4+7)
plus the speed-to-lead voice chain and WhatsApp agent (P1).

Tenant predicate on every lookup: another tenant's lead/visit/agent
is indistinguishable from a missing one (404 at the route layer).
Nothing here places a call or sends a message: reminders, voice
attempts and WhatsApp replies are queued ``approval_pending`` /
``pending_approval`` and approval only moves them to the provider
interface, which honestly reports ``not_connected`` /
``dispatched: False`` until a real provider is wired in.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import engine
from ..leads import Lead
from ..models import AuditEvent, EventOutbox, Tenant, utcnow
from ..properties import PropertyListing
from ..properties.schema import ensure_tables as _ensure_schema_tables
from ..visits import SiteVisit
from ..visits import service as visits_service
from . import (Brochure, CallAttempt, LeadEnrichment, OutboundItem,
               PresalesAgent, VisitReminder, WhatsAppSession)
from .enrichment import Enrichment, Extractor, get_extractor
from .graph import END, PresalesGraph
from .language import detect as detect_language
from .language import normalize as normalize_language
from .providers import (DispatchProvider, Scorer, default_provider,
                        draft_reply, provider_status, template_reply)
from .providers import score_lead as provider_score_lead
from .routing import route_lead
from .scoring import score_lead

DEFAULT_REMINDER_OFFSETS = (1440, 120)  # 24h and 2h before the visit
REMINDER_CHANNELS = ("whatsapp", "sms", "email", "call")

# "Called within seconds": the first attempt is due this many seconds
# after the enquiry lands.  Recorded per attempt, never just claimed.
SLA_TARGET_SECONDS = 60
MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 900  # 15 minutes between voice attempts
MAX_LIMIT = 200

TERMINAL_ATTEMPT_STATUSES = ("answered", "rejected", "fallback_queued")


class PresalesError(Exception):
    """Base class for presales domain errors."""


class NotFoundError(PresalesError):
    """Lead/visit/agent/reminder/attempt/item missing or another tenant's."""


class ValidationError(PresalesError):
    """Bad request values (422 at the route layer)."""


class ConflictError(PresalesError):
    """State does not allow this transition (409 at the route layer)."""


def ensure_tables(db_or_bind: Any = None) -> None:
    """Create/upgrade every presales table (both P3 and P1 sets).

    Accepts a Session (P3 callers), an engine/bind (P1 callers) or
    None (the app engine).
    """
    if db_or_bind is None:
        bind = engine
    elif hasattr(db_or_bind, "get_bind"):
        bind = db_or_bind.get_bind()
    else:
        bind = db_or_bind
    _ensure_schema_tables(bind, [
        Tenant.__table__, Lead.__table__, PropertyListing.__table__,
        SiteVisit.__table__, PresalesAgent.__table__,
        LeadEnrichment.__table__, VisitReminder.__table__,
        Brochure.__table__, CallAttempt.__table__, OutboundItem.__table__,
        WhatsAppSession.__table__, AuditEvent.__table__,
        EventOutbox.__table__,
    ])


def _get_lead(db: Session, tenant_id: int, lead_id: int) -> Lead:
    lead = db.scalar(select(Lead).where(
        Lead.id == lead_id, Lead.tenant_id == tenant_id))
    if lead is None:
        raise NotFoundError("lead not found")
    return lead


def _loads(db: Session, tenant_id: int) -> Dict[int, int]:
    rows = db.execute(
        select(LeadEnrichment.assigned_agent_id, func.count())
        .where(LeadEnrichment.tenant_id == tenant_id,
               LeadEnrichment.assigned_agent_id.is_not(None))
        .group_by(LeadEnrichment.assigned_agent_id)).all()
    return {int(agent_id): int(count) for agent_id, count in rows}


def enrichment_dict(row: Optional[LeadEnrichment], lead_id: int) -> Dict[str, Any]:
    """Honest empty state when a lead has not been enriched yet."""
    if row is None:
        return {"lead_id": lead_id, "enriched": False,
                "budget_min": None, "budget_max": None, "location": "",
                "city": "", "intent": "unknown", "bhk": None,
                "timeline_days": None, "language": "",
                "extraction_source": None, "score": None, "grade": None,
                "reasons": [], "next_best_action": "Enrich this lead first",
                "jev_score": None, "assigned_agent_id": None,
                "assigned_agent_name": "", "routing_reasons": []}
    return {
        "lead_id": row.lead_id, "enriched": True,
        "budget_min": row.budget_min, "budget_max": row.budget_max,
        "location": row.location, "city": row.city, "intent": row.intent,
        "bhk": row.bhk, "timeline_days": row.timeline_days,
        "language": row.language, "extraction_source": row.extraction_source,
        "score": row.score, "grade": row.grade,
        "reasons": json.loads(row.reasons_json or "[]"),
        "next_best_action": row.next_best_action,
        "jev_score": row.jev_score,
        "assigned_agent_id": row.assigned_agent_id,
        "routing_reasons": json.loads(row.routing_reasons_json or "[]"),
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def enrich_lead(db: Session, tenant_id: int, lead_id: int, *,
                use_gemini: bool = False,
                jev_score: Optional[int] = None,
                extractor: Optional[Extractor] = None,
                route: bool = True) -> Dict[str, Any]:
    """Run enrich -> score -> route for one lead and upsert the row."""
    ensure_tables(db)
    lead = _get_lead(db, tenant_id, lead_id)
    agents = list(db.scalars(select(PresalesAgent).where(
        PresalesAgent.tenant_id == tenant_id)).all())
    loads = _loads(db, tenant_id)
    existing = db.scalar(select(LeadEnrichment).where(
        LeadEnrichment.tenant_id == tenant_id,
        LeadEnrichment.lead_id == lead_id))
    if existing is not None and existing.assigned_agent_id in loads:
        # Re-routing must not count this lead against its own agent.
        loads[existing.assigned_agent_id] = max(
            0, loads[existing.assigned_agent_id] - 1)
    extract = extractor or get_extractor(use_gemini)

    def _enrich(state: Dict[str, Any]) -> Dict[str, Any]:
        return {"enrichment": extract.extract(
            message=lead.message or "", source=lead.source or "",
            budget=lead.budget)}

    def _score(state: Dict[str, Any]) -> Dict[str, Any]:
        return {"score": score_lead(
            state["enrichment"], status=lead.status or "new",
            has_phone=bool(lead.phone), source=lead.source or "",
            jev_score=jev_score)}

    def _route(state: Dict[str, Any]) -> Dict[str, Any]:
        if not route:
            return {"routing": None}
        return {"routing": route_lead(state["enrichment"], agents, loads)}

    graph = (PresalesGraph().add_node("enrich", _enrich)
             .add_node("score", _score).add_node("route", _route)
             .add_edge("enrich", "score").add_edge("score", "route")
             .add_edge("route", None).set_entry_point("enrich").compile())
    state = graph.invoke({})
    enrichment: Enrichment = state["enrichment"]
    scored = state["score"]
    routing = state["routing"]

    row = existing or LeadEnrichment(tenant_id=tenant_id, lead_id=lead_id)
    row.budget_min, row.budget_max = enrichment.budget_min, enrichment.budget_max
    row.location, row.city = enrichment.location, enrichment.city
    row.intent, row.bhk = enrichment.intent, enrichment.bhk
    row.timeline_days, row.language = enrichment.timeline_days, enrichment.language
    row.extraction_source = enrichment.source
    row.score, row.grade = scored.score, scored.grade
    row.reasons_json = json.dumps(scored.reasons, ensure_ascii=False)
    row.next_best_action = scored.next_best_action
    row.jev_score = jev_score
    if routing is not None:
        row.assigned_agent_id = routing.agent_id
        row.routing_reasons_json = json.dumps(routing.reasons, ensure_ascii=False)
    row.updated_at = utcnow()
    db.add(row)
    db.commit()
    result = enrichment_dict(row, lead_id)
    result["assigned_agent_name"] = routing.agent_name if routing else ""
    return result


def enrich_all(db: Session, tenant_id: int, *, limit: int = 200,
               use_gemini: bool = False) -> Dict[str, Any]:
    """Enrich every lead of this tenant that has no enrichment yet."""
    ensure_tables(db)
    done_ids = select(LeadEnrichment.lead_id).where(
        LeadEnrichment.tenant_id == tenant_id)
    leads = list(db.scalars(select(Lead).where(
        Lead.tenant_id == tenant_id, Lead.id.not_in(done_ids))
        .order_by(Lead.id).limit(limit)).all())
    results = [enrich_lead(db, tenant_id, lead.id, use_gemini=use_gemini)
               for lead in leads]
    return {"enriched": len(results), "leads": results}


def get_enrichment(db: Session, tenant_id: int, lead_id: int) -> Dict[str, Any]:
    ensure_tables(db)
    _get_lead(db, tenant_id, lead_id)
    row = db.scalar(select(LeadEnrichment).where(
        LeadEnrichment.tenant_id == tenant_id,
        LeadEnrichment.lead_id == lead_id))
    result = enrichment_dict(row, lead_id)
    if row is not None and row.assigned_agent_id:
        agent = db.scalar(select(PresalesAgent).where(
            PresalesAgent.id == row.assigned_agent_id,
            PresalesAgent.tenant_id == tenant_id))
        result["assigned_agent_name"] = agent.name if agent else ""
    return result


def create_agent(db: Session, tenant_id: int, *, name: str,
                 languages: str = "", locations: str = "",
                 budget_min: Optional[int] = None,
                 budget_max: Optional[int] = None,
                 capacity: int = 50) -> PresalesAgent:
    ensure_tables(db)
    if not name.strip():
        raise ValidationError("agent name must not be empty")
    if capacity < 1:
        raise ValidationError("capacity must be at least 1")
    if budget_min is not None and budget_max is not None and budget_min > budget_max:
        raise ValidationError("budget_min must not exceed budget_max")
    agent = PresalesAgent(
        tenant_id=tenant_id, name=name.strip(), languages=languages.lower(),
        locations=locations.lower(), budget_min=budget_min,
        budget_max=budget_max, capacity=capacity, active=1)
    db.add(agent)
    db.commit()
    return agent


def agent_dict(agent: PresalesAgent, load: int = 0) -> Dict[str, Any]:
    return {"id": agent.id, "tenant_id": agent.tenant_id, "name": agent.name,
            "languages": agent.languages, "locations": agent.locations,
            "budget_min": agent.budget_min, "budget_max": agent.budget_max,
            "capacity": agent.capacity, "active": bool(agent.active),
            "load": load}


def list_agents(db: Session, tenant_id: int) -> List[Dict[str, Any]]:
    ensure_tables(db)
    loads = _loads(db, tenant_id)
    agents = db.scalars(select(PresalesAgent).where(
        PresalesAgent.tenant_id == tenant_id)
        .order_by(PresalesAgent.id)).all()
    return [agent_dict(agent, loads.get(agent.id, 0)) for agent in agents]


def reminder_dict(row: VisitReminder) -> Dict[str, Any]:
    remind_at = row.remind_at
    if remind_at is not None and remind_at.tzinfo is None:
        remind_at = remind_at.replace(tzinfo=timezone.utc)
    return {"id": row.id, "tenant_id": row.tenant_id, "visit_id": row.visit_id,
            "lead_id": row.lead_id, "channel": row.channel,
            "offset_minutes": row.offset_minutes,
            "remind_at": remind_at.isoformat() if remind_at else None,
            "status": row.status, "message_preview": row.message_preview,
            "dispatched": False}


def queue_visit_reminders(db: Session, tenant_id: int, visit_id: int, *,
                          offsets: Sequence[int] = DEFAULT_REMINDER_OFFSETS,
                          channel: str = "whatsapp") -> List[Dict[str, Any]]:
    """Queue approval-gated reminders for a scheduled visit.

    Idempotent per (visit, offset, channel). Offsets whose remind
    time is already past are skipped and reported, never backdated.
    Nothing is sent.
    """
    ensure_tables(db)
    if channel not in REMINDER_CHANNELS:
        raise ValidationError(
            "channel must be one of: " + ", ".join(REMINDER_CHANNELS))
    visit = db.scalar(select(SiteVisit).where(
        SiteVisit.id == visit_id, SiteVisit.tenant_id == tenant_id))
    if visit is None:
        raise NotFoundError("visit not found")
    if (visit.status or "scheduled") != "scheduled":
        raise ConflictError(
            "reminders can only be queued for a scheduled visit (status is %s)"
            % visit.status)
    lead = _get_lead(db, tenant_id, visit.lead_id)
    slot = visit.slot_at
    if slot.tzinfo is None:
        slot = slot.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    queued: List[Dict[str, Any]] = []
    for offset in offsets:
        if offset < 0:
            raise ValidationError("offset_minutes must not be negative")
        remind_at = slot - timedelta(minutes=int(offset))
        existing = db.scalar(select(VisitReminder).where(
            VisitReminder.tenant_id == tenant_id,
            VisitReminder.visit_id == visit_id,
            VisitReminder.offset_minutes == int(offset),
            VisitReminder.channel == channel))
        if existing is not None:
            queued.append({**reminder_dict(existing), "duplicate": True})
            continue
        if remind_at <= now:
            queued.append({"visit_id": visit_id, "offset_minutes": int(offset),
                           "channel": channel, "status": "skipped_past",
                           "remind_at": remind_at.isoformat(),
                           "dispatched": False})
            continue
        row = VisitReminder(
            tenant_id=tenant_id, visit_id=visit_id, lead_id=visit.lead_id,
            channel=channel, offset_minutes=int(offset),
            remind_at=remind_at.replace(tzinfo=None),
            status="pending_approval",
            message_preview=(
                "Namaste %s, aapki site visit %s par scheduled hai. "
                "Confirm karne ke liye reply karein."
                % (lead.name, slot.astimezone(timezone.utc).strftime("%d %b %Y %H:%M UTC"))))
        db.add(row)
        db.flush()
        queued.append({**reminder_dict(row), "duplicate": False})
    db.commit()
    return queued


def list_reminders(db: Session, tenant_id: int, *,
                   status: Optional[str] = None,
                   visit_id: Optional[int] = None) -> List[Dict[str, Any]]:
    ensure_tables(db)
    stmt = select(VisitReminder).where(VisitReminder.tenant_id == tenant_id)
    if status:
        stmt = stmt.where(VisitReminder.status == status)
    if visit_id is not None:
        stmt = stmt.where(VisitReminder.visit_id == visit_id)
    rows = db.scalars(stmt.order_by(VisitReminder.remind_at,
                                    VisitReminder.id)).all()
    return [reminder_dict(row) for row in rows]


def decide_reminder(db: Session, tenant_id: int, reminder_id: int,
                    *, approve: bool) -> Dict[str, Any]:
    """Approve (queue for a future sender) or cancel. Never dispatches."""
    ensure_tables(db)
    row = db.scalar(select(VisitReminder).where(
        VisitReminder.id == reminder_id,
        VisitReminder.tenant_id == tenant_id))
    if row is None:
        raise NotFoundError("reminder not found")
    if row.status != "pending_approval":
        raise ConflictError("reminder is already %s" % row.status)
    row.status = "approved_queued" if approve else "cancelled"
    row.decided_at = utcnow()
    db.commit()
    return reminder_dict(row)


# ----------------------------------------------------------------------
# Speed-to-lead + WhatsApp agent (P1)
# ----------------------------------------------------------------------

def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso(value: Optional[datetime]) -> Optional[str]:
    aware = _aware(value)
    return aware.isoformat() if aware else None


def _now(now: Optional[datetime]) -> datetime:
    return _aware(now) or utcnow()


def _emit(db: Session, tenant_id: int, action: str, target: str,
          payload: Dict[str, Any]) -> None:
    db.add(AuditEvent(tenant_id=tenant_id, actor="presales", action=action,
                      target=target,
                      meta=json.dumps(payload, ensure_ascii=False)))
    db.add(EventOutbox(tenant_id=tenant_id, kind=action,
                       payload=json.dumps(payload, ensure_ascii=False)))


def _key(*parts: Any) -> str:
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


# ----------------------------------------------------------------------
# Serialisers
# ----------------------------------------------------------------------

def attempt_dict(row: CallAttempt) -> Dict[str, Any]:
    return {
        "id": row.id, "tenant_id": row.tenant_id, "lead_id": row.lead_id,
        "attempt_no": row.attempt_no, "channel": row.channel,
        "language": row.language, "status": row.status,
        "sla_target_seconds": row.sla_target_seconds,
        "enquiry_at": _iso(row.enquiry_at), "due_at": _iso(row.due_at),
        "queued_at": _iso(row.queued_at),
        "seconds_to_queue": row.seconds_to_queue,
        "seconds_to_call": row.seconds_to_queue,
        "sla_met": bool(row.sla_met), "provider": row.provider,
        "detail": row.detail or "",
        "created_at": _iso(row.created_at),
    }


def outbound_dict(row: OutboundItem) -> Dict[str, Any]:
    return {
        "id": row.id, "tenant_id": row.tenant_id, "lead_id": row.lead_id,
        "kind": row.kind, "language": row.language, "body": row.body,
        "brochure_id": row.brochure_id, "property_id": row.property_id,
        "status": row.status, "provider": row.provider,
        "drafted_by": row.drafted_by, "detail": row.detail or "",
        "created_at": _iso(row.created_at),
    }


def brochure_dict(row: Brochure) -> Dict[str, Any]:
    return {"id": row.id, "tenant_id": row.tenant_id,
            "property_id": row.property_id, "title": row.title,
            "asset_ref": row.asset_ref, "language": row.language,
            "created_at": _iso(row.created_at)}


def session_dict(row: WhatsAppSession) -> Dict[str, Any]:
    try:
        context = json.loads(row.context or "{}")
    except ValueError:
        context = {}
    return {"id": row.id, "tenant_id": row.tenant_id,
            "lead_id": row.lead_id, "language": row.language,
            "state": row.state, "last_intent": row.last_intent,
            "context": context, "updated_at": _iso(row.updated_at)}


# ----------------------------------------------------------------------
# Flow 1: speed-to-lead
# ----------------------------------------------------------------------

def _queue_attempt(db: Session, tenant_id: int, lead: Lead, attempt_no: int,
                   language: str, enquiry_at: datetime, due_at: datetime,
                   now: datetime, sla_target_seconds: int,
                   queued_from: Optional[datetime] = None) -> CallAttempt:
    key = "stl:%d:%d:%d" % (tenant_id, lead.id, attempt_no)
    existing = db.scalar(select(CallAttempt).where(
        CallAttempt.tenant_id == tenant_id,
        CallAttempt.idempotency_key == key))
    if existing is not None:
        return existing
    # SLA seconds are measured from the enquiry for attempt #1 and
    # from the retry decision for later attempts.
    seconds = max(0.0, (now - (queued_from or enquiry_at)).total_seconds())
    row = CallAttempt(
        tenant_id=tenant_id, lead_id=lead.id, attempt_no=attempt_no,
        channel="voice", language=language, status="approval_pending",
        sla_target_seconds=sla_target_seconds, enquiry_at=enquiry_at,
        due_at=due_at, queued_at=now, seconds_to_queue=round(seconds, 3),
        sla_met=seconds <= sla_target_seconds, provider="not_connected",
        detail="queued for approval; no call placed",
        idempotency_key=key)
    db.add(row)
    db.flush()
    _emit(db, tenant_id, "presales.call_queued", "lead:%d" % lead.id,
          {"attempt_id": row.id, "attempt_no": attempt_no,
           "language": language, "sla_target_seconds": sla_target_seconds,
           "seconds_to_queue": row.seconds_to_queue,
           "sla_met": row.sla_met})
    return row


def on_new_enquiry(db: Session, tenant_id: int, lead_id: int,
                   language: Optional[str] = None,
                   message: str = "",
                   enquiry_at: Optional[datetime] = None,
                   now: Optional[datetime] = None,
                   sla_target_seconds: int = SLA_TARGET_SECONDS,
                   scorer: Optional[Scorer] = None) -> Dict[str, Any]:
    """Queue speed-to-lead attempt #1 for a new enquiry (idempotent).

    Language: explicit preference, else detected from the enquiry
    message, else Hinglish (the default buyer language here).
    """
    ensure_tables(db.get_bind())
    if sla_target_seconds <= 0:
        raise ValidationError("sla_target_seconds must be positive")
    lead = _get_lead(db, tenant_id, lead_id)
    moment = _now(now)
    landed = _aware(enquiry_at) or _aware(lead.created_at) or moment

    def pick_language(state: Dict[str, Any]) -> Dict[str, Any]:
        chosen = normalize_language(language)
        if chosen is None and (message or lead.message):
            chosen = detect_language(message or lead.message or "")
        return {"language": chosen or "hinglish"}

    def queue_first(state: Dict[str, Any]) -> Dict[str, Any]:
        row = _queue_attempt(
            db, tenant_id, lead, 1, state["language"], landed,
            landed + timedelta(seconds=sla_target_seconds), moment,
            sla_target_seconds)
        return {"attempt": row}

    graph = PresalesGraph()
    graph.add_node("pick_language", pick_language)
    graph.add_node("queue_first_attempt", queue_first)
    graph.set_entry_point("pick_language")
    graph.add_edge("pick_language", "queue_first_attempt")
    graph.add_edge("queue_first_attempt", END)
    state = graph.compile().invoke({})
    db.commit()
    result = attempt_dict(state["attempt"])
    result["scoring"] = provider_score_lead(
        scorer, {"lead_id": lead.id, "source": lead.source,
                 "budget": lead.budget, "message": lead.message})
    return result


def record_attempt_outcome(db: Session, tenant_id: int, attempt_id: int,
                           outcome: str,
                           now: Optional[datetime] = None,
                           detail: str = "") -> Dict[str, Any]:
    """Record a provider/operator outcome; retry or WhatsApp-fallback.

    ``answered`` closes the chain.  ``no_answer``/``busy``/``failed``
    queue the next voice attempt until ``MAX_ATTEMPTS``, then queue
    the WhatsApp fallback message (approval-pending, like everything).
    """
    ensure_tables(db.get_bind())
    if outcome not in ("answered", "no_answer", "busy", "failed"):
        raise ValidationError("unknown outcome %r" % outcome)
    row = db.scalar(select(CallAttempt).where(
        CallAttempt.id == attempt_id, CallAttempt.tenant_id == tenant_id))
    if row is None:
        raise NotFoundError("attempt not found")
    if row.status in TERMINAL_ATTEMPT_STATUSES:
        raise ConflictError("attempt already closed (%s)" % row.status)
    if row.status == "approval_pending":
        raise ConflictError(
            "attempt is still approval_pending; approve it before "
            "recording an outcome")
    moment = _now(now)
    lead = _get_lead(db, tenant_id, row.lead_id)
    row.status = outcome
    if detail:
        row.detail = detail
    _emit(db, tenant_id, "presales.call_outcome", "lead:%d" % lead.id,
          {"attempt_id": row.id, "attempt_no": row.attempt_no,
           "outcome": outcome})
    next_step: Dict[str, Any] = {"attempt": attempt_dict(row),
                                 "next_attempt": None,
                                 "fallback": None}
    if outcome == "answered":
        db.commit()
        return next_step
    if row.attempt_no < MAX_ATTEMPTS:
        enquiry_at = _aware(row.enquiry_at) or moment
        retry = _queue_attempt(
            db, tenant_id, lead, row.attempt_no + 1, row.language,
            enquiry_at, moment + timedelta(seconds=RETRY_DELAY_SECONDS),
            moment, row.sla_target_seconds, queued_from=moment)
        retry.detail = ("retry after %s; due in %d seconds"
                        % (outcome, RETRY_DELAY_SECONDS))
        next_step["next_attempt"] = attempt_dict(retry)
    else:
        row.status = "fallback_queued"
        body = template_reply("fallback", row.language, lead.name)
        item = _queue_outbound(
            db, tenant_id, lead, "fallback_message", row.language, body,
            "template", key="stl-fallback:%d:%d" % (tenant_id, lead.id),
            detail="voice attempts exhausted; WhatsApp fallback queued "
                   "for approval, not sent")
        next_step["attempt"] = attempt_dict(row)
        next_step["fallback"] = outbound_dict(item)
    db.commit()
    return next_step


# ----------------------------------------------------------------------
# Outbound queue + approval gate
# ----------------------------------------------------------------------

def _queue_outbound(db: Session, tenant_id: int, lead: Lead, kind: str,
                    language: str, body: str, drafted_by: str, key: str,
                    brochure_id: Optional[int] = None,
                    property_id: Optional[int] = None,
                    detail: str = "") -> OutboundItem:
    existing = db.scalar(select(OutboundItem).where(
        OutboundItem.tenant_id == tenant_id,
        OutboundItem.idempotency_key == key))
    if existing is not None:
        return existing
    row = OutboundItem(
        tenant_id=tenant_id, lead_id=lead.id, kind=kind, language=language,
        body=body, brochure_id=brochure_id, property_id=property_id,
        status="approval_pending", provider="not_connected",
        drafted_by=drafted_by, detail=detail, idempotency_key=key)
    db.add(row)
    db.flush()
    _emit(db, tenant_id, "presales.outbound_queued", "lead:%d" % lead.id,
          {"item_id": row.id, "kind": kind, "language": language,
           "drafted_by": drafted_by})
    return row


def decide_attempt(db: Session, tenant_id: int, attempt_id: int,
                   decision: str, decided_by: str,
                   provider: Optional[DispatchProvider] = None,
                   now: Optional[datetime] = None) -> Dict[str, Any]:
    """Approve/reject a queued voice attempt (approval gate)."""
    ensure_tables(db.get_bind())
    row = db.scalar(select(CallAttempt).where(
        CallAttempt.id == attempt_id, CallAttempt.tenant_id == tenant_id))
    if row is None:
        raise NotFoundError("attempt not found")
    if row.status != "approval_pending":
        raise ConflictError("attempt already decided (%s)" % row.status)
    if decision not in ("approve", "reject"):
        raise ValidationError("decision must be approve or reject")
    row.decided_by = decided_by
    row.decided_at = _now(now)
    if decision == "reject":
        row.status = "rejected"
        row.detail = "rejected by %s; no call placed" % decided_by
    else:
        result = (provider or default_provider()).dispatch(
            "voice_call", {"lead_id": row.lead_id,
                           "language": row.language,
                           "attempt_no": row.attempt_no})
        row.status = result.get("status", "approved_not_connected")
        row.provider = result.get("provider", "not_connected")
        row.detail = result.get("detail", "")
    _emit(db, tenant_id, "presales.call_" + decision,
          "lead:%d" % row.lead_id,
          {"attempt_id": row.id, "status": row.status})
    db.commit()
    return attempt_dict(row)


def decide_outbound(db: Session, tenant_id: int, item_id: int,
                    decision: str, decided_by: str,
                    provider: Optional[DispatchProvider] = None,
                    now: Optional[datetime] = None) -> Dict[str, Any]:
    """Approve/reject a queued WhatsApp item (approval gate)."""
    ensure_tables(db.get_bind())
    row = db.scalar(select(OutboundItem).where(
        OutboundItem.id == item_id, OutboundItem.tenant_id == tenant_id))
    if row is None:
        raise NotFoundError("outbound item not found")
    if row.status != "approval_pending":
        raise ConflictError("item already decided (%s)" % row.status)
    if decision not in ("approve", "reject"):
        raise ValidationError("decision must be approve or reject")
    row.decided_by = decided_by
    row.decided_at = _now(now)
    if decision == "reject":
        row.status = "rejected"
        row.detail = "rejected by %s; nothing sent" % decided_by
    else:
        result = (provider or default_provider()).dispatch(
            row.kind, {"lead_id": row.lead_id, "language": row.language,
                       "brochure_id": row.brochure_id,
                       "property_id": row.property_id})
        row.status = result.get("status", "approved_not_connected")
        row.provider = result.get("provider", "not_connected")
        row.detail = result.get("detail", "")
    _emit(db, tenant_id, "presales.outbound_" + decision,
          "lead:%d" % row.lead_id,
          {"item_id": row.id, "kind": row.kind, "status": row.status})
    db.commit()
    return outbound_dict(row)


# ----------------------------------------------------------------------
# Brochures
# ----------------------------------------------------------------------

def register_brochure(db: Session, tenant_id: int, title: str,
                      asset_ref: str, property_id: Optional[int] = None,
                      language: Optional[str] = None) -> Dict[str, Any]:
    ensure_tables(db.get_bind())
    if not (title or "").strip() or not (asset_ref or "").strip():
        raise ValidationError("title and asset_ref are required")
    if property_id is not None:
        prop = db.scalar(select(PropertyListing).where(
            PropertyListing.id == property_id,
            PropertyListing.tenant_id == tenant_id))
        if prop is None:
            raise NotFoundError("property not found")
    row = Brochure(tenant_id=tenant_id, property_id=property_id,
                   title=title.strip(), asset_ref=asset_ref.strip(),
                   language=normalize_language(language) or "en")
    db.add(row)
    db.commit()
    return brochure_dict(row)


def list_brochures(db: Session, tenant_id: int,
                   property_id: Optional[int] = None) -> List[Dict[str, Any]]:
    ensure_tables(db.get_bind())
    stmt = select(Brochure).where(Brochure.tenant_id == tenant_id)
    if property_id is not None:
        stmt = stmt.where(Brochure.property_id == property_id)
    rows = db.scalars(stmt.order_by(Brochure.id.desc()).limit(MAX_LIMIT)).all()
    return [brochure_dict(r) for r in rows]


def _find_brochure(db: Session, tenant_id: int,
                   property_id: Optional[int],
                   language: str) -> Optional[Brochure]:
    stmt = select(Brochure).where(Brochure.tenant_id == tenant_id)
    if property_id is not None:
        stmt = stmt.where(Brochure.property_id == property_id)
    rows = db.scalars(stmt.order_by(Brochure.id.desc())).all()
    for row in rows:
        if row.language == language:
            return row
    return rows[0] if rows else None


# ----------------------------------------------------------------------
# Flow 2: WhatsApp agent
# ----------------------------------------------------------------------

_INTENT_PATTERNS = (
    ("handover", r"\b(human|agent|person|call me|baat kar|baat karni|"
                 r"insaan|aadmi|representative)\b|बात कर|इंसान"),
    ("brochure", r"\b(brochure|pamphlet|pdf|details bhej|bhej do|"
                 r"bhejiye|send details|send brochure)\b|ब्रोशर|भेज"),
    ("visit", r"\b(site visit|visit|dekhna|dikhao|dikhaiye|aana hai|"
              r"aaunga|aaungi|appointment|book)\b|विज़िट|देखना|दिखा"),
    ("price", r"\b(price|rate|cost|kitna|kitne|daam|kimat|keemat|"
              r"budget|lakh|crore|karod)\b|कीमत|दाम|कितना|कितने"),
    ("greeting", r"^\s*(hi|hello|hey|namaste|namaskar|good morning|"
                 r"good evening)\b|नमस्ते|नमस्कार"),
)


def classify_intent(text: str) -> str:
    body = (text or "").lower()
    for intent, pattern in _INTENT_PATTERNS:
        if re.search(pattern, body):
            return intent
    return "general"


def _get_session(db: Session, tenant_id: int, lead: Lead,
                 language: str) -> WhatsAppSession:
    row = db.scalar(select(WhatsAppSession).where(
        WhatsAppSession.tenant_id == tenant_id,
        WhatsAppSession.lead_id == lead.id))
    if row is None:
        row = WhatsAppSession(tenant_id=tenant_id, lead_id=lead.id,
                              language=language, state="greeting",
                              context="{}")
        db.add(row)
        db.flush()
    return row


def whatsapp_inbound(db: Session, tenant_id: int, lead_id: int, text: str,
                     property_id: Optional[int] = None,
                     slot_at: Optional[datetime] = None,
                     language: Optional[str] = None,
                     now: Optional[datetime] = None) -> Dict[str, Any]:
    """Handle one inbound WhatsApp message; queue, never send.

    Returns the session state plus every queued item (reply, brochure
    share, visit confirmation) in ``approval_pending``.  A visit is
    booked through ``app.visits`` only when both a property and a
    concrete future slot are supplied; otherwise the agent asks for
    the slot.  A brochure is shared only if one is registered.
    """
    ensure_tables(db.get_bind())
    if not (text or "").strip():
        raise ValidationError("text is required")
    lead = _get_lead(db, tenant_id, lead_id)
    moment = _now(now)
    stamp = moment.isoformat()

    def understand(state: Dict[str, Any]) -> Dict[str, Any]:
        existing = db.scalar(select(WhatsAppSession).where(
            WhatsAppSession.tenant_id == tenant_id,
            WhatsAppSession.lead_id == lead.id))
        explicit = normalize_language(language)
        if explicit is not None:
            chosen = explicit
        elif re.search(r"[A-Za-zऀ-ॿ]", text):
            # The buyer's own script/words win over the stored
            # preference: switching to Hindi or English switches back.
            chosen = detect_language(text)
        elif existing is not None:
            chosen = existing.language
        else:
            chosen = "hinglish"
        return {"language": chosen, "intent": classify_intent(text)}

    def act(state: Dict[str, Any]) -> Dict[str, Any]:
        lang, intent = state["language"], state["intent"]
        session = _get_session(db, tenant_id, lead, lang)
        session.language = lang
        session.last_intent = intent
        try:
            context = json.loads(session.context or "{}")
        except ValueError:
            context = {}
        context["last_message_at"] = stamp
        if property_id is not None:
            context["property_id"] = property_id
        queued: List[OutboundItem] = []
        visit = None
        brochure_status = None
        reply_intent = intent

        if intent == "brochure":
            brochure = _find_brochure(db, tenant_id, property_id, lang)
            if brochure is None:
                brochure_status = "not_registered"
                reply_intent = "brochure_unavailable"
                session.state = "qualifying"
            else:
                brochure_status = "queued_for_approval"
                session.state = "brochure_offered"
                queued.append(_queue_outbound(
                    db, tenant_id, lead, "brochure_share", lang,
                    "%s: %s" % (brochure.title, brochure.asset_ref),
                    "template",
                    key="wa-brochure:%s" % _key(tenant_id, lead.id,
                                                brochure.id, stamp),
                    brochure_id=brochure.id,
                    property_id=brochure.property_id,
                    detail="brochure share queued for approval, not sent"))
        elif intent == "visit":
            if property_id is not None and slot_at is not None:
                booked = visits_service.book_visit(
                    db, tenant_id, lead.id, property_id, slot_at)
                visit = visits_service.visit_dict(booked)
                session.state = "booked"
                reply_intent = "visit_booked"
                context["visit_id"] = booked.id
            else:
                session.state = "visit_booking"
        elif intent == "handover":
            session.state = "handover"
        elif intent == "greeting":
            session.state = "qualifying"
        else:
            session.state = "qualifying"

        slot_label = _iso(slot_at) or ""
        drafted = draft_reply(reply_intent, lang, lead.name,
                              message=text, slot=slot_label)
        kind = ("visit_confirmation" if reply_intent == "visit_booked"
                else "whatsapp_reply")
        queued.append(_queue_outbound(
            db, tenant_id, lead, kind, lang, drafted["body"],
            drafted["drafted_by"],
            key="wa-reply:%s" % _key(tenant_id, lead.id, stamp, text),
            property_id=property_id,
            detail="reply drafted and queued for approval, not sent"))
        session.context = json.dumps(context, ensure_ascii=False)
        db.flush()
        return {"session": session, "queued": queued, "visit": visit,
                "brochure_status": brochure_status}

    graph = PresalesGraph()
    graph.add_node("understand", understand)
    graph.add_node("act", act)
    graph.set_entry_point("understand")
    graph.add_edge("understand", "act")
    graph.add_edge("act", END)
    state = graph.compile().invoke({})
    db.commit()
    return {
        "lead_id": lead.id, "language": state["language"],
        "intent": state["intent"],
        "session": session_dict(state["session"]),
        "queued": [outbound_dict(r) for r in state["queued"]],
        "visit": state["visit"],
        "brochure_status": state["brochure_status"],
        "sent": False,
        "detail": "queued for approval; nothing sent",
    }


# ----------------------------------------------------------------------
# Reads / status (per-enquiry call status for the presales screens)
# ----------------------------------------------------------------------

def list_attempts(db: Session, tenant_id: int,
                  lead_id: Optional[int] = None,
                  status: Optional[str] = None,
                  limit: int = 50) -> List[Dict[str, Any]]:
    ensure_tables(db.get_bind())
    stmt = select(CallAttempt).where(CallAttempt.tenant_id == tenant_id)
    if lead_id is not None:
        stmt = stmt.where(CallAttempt.lead_id == lead_id)
    if status:
        stmt = stmt.where(CallAttempt.status == status)
    rows = db.scalars(stmt.order_by(CallAttempt.id.desc())
                      .limit(min(limit, MAX_LIMIT))).all()
    return [attempt_dict(r) for r in rows]


def list_outbound(db: Session, tenant_id: int,
                  lead_id: Optional[int] = None,
                  status: Optional[str] = None,
                  kind: Optional[str] = None,
                  limit: int = 50) -> List[Dict[str, Any]]:
    ensure_tables(db.get_bind())
    stmt = select(OutboundItem).where(OutboundItem.tenant_id == tenant_id)
    if lead_id is not None:
        stmt = stmt.where(OutboundItem.lead_id == lead_id)
    if status:
        stmt = stmt.where(OutboundItem.status == status)
    if kind:
        stmt = stmt.where(OutboundItem.kind == kind)
    rows = db.scalars(stmt.order_by(OutboundItem.id.desc())
                      .limit(min(limit, MAX_LIMIT))).all()
    return [outbound_dict(r) for r in rows]


def speed_to_lead_status(db: Session, tenant_id: int,
                         limit: int = 50) -> Dict[str, Any]:
    """Per-enquiry call status / seconds-to-call / language + counts."""
    ensure_tables(db.get_bind())
    rows = db.scalars(select(CallAttempt).where(
        CallAttempt.tenant_id == tenant_id)
        .order_by(CallAttempt.id.desc())
        .limit(min(limit, MAX_LIMIT))).all()
    latest: Dict[int, CallAttempt] = {}
    for row in rows:  # newest first: first sighting per lead is latest
        latest.setdefault(row.lead_id, row)
    enquiries = []
    for lead_id, row in latest.items():
        lead = db.scalar(select(Lead).where(
            Lead.id == lead_id, Lead.tenant_id == tenant_id))
        enquiries.append({
            "lead_id": lead_id,
            "lead_name": lead.name if lead else None,
            "call_status": row.status, "attempt_no": row.attempt_no,
            "language": row.language,
            "seconds_to_call": row.seconds_to_queue,
            "sla_target_seconds": row.sla_target_seconds,
            "sla_met": bool(row.sla_met),
            "enquiry_at": _iso(row.enquiry_at),
            "due_at": _iso(row.due_at),
        })
    pending_attempts = sum(1 for r in rows
                           if r.status == "approval_pending")
    pending_outbound = db.scalars(select(OutboundItem).where(
        OutboundItem.tenant_id == tenant_id,
        OutboundItem.status == "approval_pending")).all()
    return {
        "enquiries": enquiries,
        "counts": {
            "attempts_shown": len(rows),
            "attempts_approval_pending": pending_attempts,
            "outbound_approval_pending": len(pending_outbound),
            "sla_met": sum(1 for r in rows if r.sla_met),
            "sla_missed": sum(1 for r in rows if not r.sla_met),
        },
        "providers": provider_status(),
        "sla_target_seconds": SLA_TARGET_SECONDS,
        "max_attempts": MAX_ATTEMPTS,
    }
