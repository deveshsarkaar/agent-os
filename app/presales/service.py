"""Presales service: speed-to-lead voice chain + WhatsApp agent.

Flow 1 (speed-to-lead): a new enquiry immediately queues voice
attempt #1 in the buyer's language with the SLA target recorded
(enquiry time, due time, seconds-to-queue, met/missed).  The attempt
sits in ``approval_pending``; approval hands it to the dispatch
provider interface, which today honestly reports ``not_connected``.
A recorded no-answer/busy/failed outcome queues the next attempt
(up to ``MAX_ATTEMPTS``); after the last one the chain falls back to
a queued WhatsApp message.  Outcomes are recorded by the provider
webhook / operator -- this module never invents a call result.

Flow 2 (WhatsApp agent): an inbound buyer message is classified,
answered with a drafted reply (Gemini when configured, labelled
template otherwise) queued for approval, a registered brochure is
queued for sharing when asked, and a site visit is booked through
the existing ``app.visits`` service when the buyer gives a slot.
Nothing is sent from here; approval + a connected provider are both
required before anything leaves the queue.

Both flows run as small graphs (``app.presales.graph``) with the
add_node/add_edge/compile/invoke interface, so the state machine is
explicit and testable node by node.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import engine
from ..leads import Lead
from ..models import AuditEvent, EventOutbox, Tenant, utcnow
from ..properties import PropertyListing
from ..properties.schema import ensure_tables as _ensure_schema_tables
from ..visits import service as visits_service
from . import Brochure, CallAttempt, OutboundItem, WhatsAppSession
from .graph import END, PresalesGraph
from .language import detect as detect_language
from .language import normalize as normalize_language
from .providers import (DispatchProvider, Scorer, default_provider,
                        draft_reply, provider_status, score_lead,
                        template_reply)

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
    """Lead/property/attempt/item missing or another tenant's."""


class ConflictError(PresalesError):
    """State transition not allowed from the current status."""


class ValidationError(PresalesError):
    """Field values failed domain validation (-> 422)."""


def ensure_tables(bind: Any = None) -> None:
    _ensure_schema_tables(bind if bind is not None else engine, [
        Tenant.__table__, Lead.__table__, PropertyListing.__table__,
        Brochure.__table__, CallAttempt.__table__, OutboundItem.__table__,
        WhatsAppSession.__table__, AuditEvent.__table__,
        EventOutbox.__table__,
    ])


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


def _get_lead(db: Session, tenant_id: int, lead_id: int) -> Lead:
    lead = db.scalar(select(Lead).where(
        Lead.id == lead_id, Lead.tenant_id == tenant_id))
    if lead is None:
        raise NotFoundError("lead not found")
    return lead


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
    result["scoring"] = score_lead(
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
