"""Presales service: enrich -> score -> route, and reminder queueing.

Tenant predicate on every lookup: another tenant's lead/visit/agent
is indistinguishable from a missing one (404 at the route layer).
Reminders are queued ``pending_approval``; approving one only marks
it ``approved_queued`` — dispatch is a future sender's job and is
reported honestly as ``dispatched: False``.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import Base
from ..leads import Lead
from ..models import utcnow
from ..visits import SiteVisit
from . import LeadEnrichment, PresalesAgent, VisitReminder
from .enrichment import Enrichment, Extractor, get_extractor
from .graph import PresalesGraph
from .routing import route_lead
from .scoring import score_lead

DEFAULT_REMINDER_OFFSETS = (1440, 120)  # 24h and 2h before the visit
REMINDER_CHANNELS = ("whatsapp", "sms", "email", "call")


class NotFoundError(Exception):
    """Lead/visit/agent/reminder missing or owned by another tenant."""


class ValidationError(Exception):
    """Bad request values (422 at the route layer)."""


class ConflictError(Exception):
    """State does not allow this transition (409 at the route layer)."""


def ensure_tables(db: Session) -> None:
    Base.metadata.create_all(bind=db.get_bind(), tables=[
        Lead.__table__, SiteVisit.__table__, PresalesAgent.__table__,
        LeadEnrichment.__table__, VisitReminder.__table__])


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
