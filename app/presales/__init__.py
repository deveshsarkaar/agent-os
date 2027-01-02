"""Presales: enrichment/scoring/routing/reminders (P3 4+7) +
    speed-to-lead voice chain and WhatsApp agent (P1).

Presales intelligence (P3 items 4+7): lead enrichment + automation.

Item 4 — every lead can be enriched with budget, location and intent
(plus bhk, timeline, language) extracted from its own message/source.
Item 7 — explainable lead scoring, tenant-scoped routing to presales
agents (language/location/budget/load) and site-visit reminders that
are only ever *queued* behind an approval gate: nothing in this
package sends a message, calls a customer or dispatches a reminder.

All tables are tenant-scoped (``tenant_id`` on every row, explicit
tenant predicate on every query, Postgres RLS via
``app.db.RLS_TENANT_TABLES``). Money is integer rupees.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import utcnow

__all__ = [
    "LeadEnrichment", "PresalesAgent", "VisitReminder",
    "CallAttempt", "OutboundItem", "Brochure", "WhatsAppSession",
    "LANGUAGES", "ATTEMPT_STATUSES", "OUTBOUND_KINDS", "OUTBOUND_STATUSES",
    "SESSION_STATES",
    "ACTIVITY_KINDS", "OUTBOX_STATUSES", "CrmActivity", "CrmOutboxEntry",
]


class LeadEnrichment(Base):
    """One enrichment+score+routing row per lead (upserted in place)."""

    __tablename__ = "lead_enrichments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "lead_id", name="uq_lead_enrichment_lead"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    # Enrichment (item 4). Empty/None means "not stated by the lead" —
    # never invented.
    budget_min: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    budget_max: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    location: Mapped[str] = mapped_column(String(200), default="", server_default="")
    city: Mapped[str] = mapped_column(String(120), default="", server_default="")
    intent: Mapped[str] = mapped_column(String(32), default="unknown", server_default="unknown")
    bhk: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    timeline_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    language: Mapped[str] = mapped_column(String(32), default="", server_default="")
    extraction_source: Mapped[str] = mapped_column(
        String(32), default="deterministic", server_default="deterministic")
    # Scoring (item 7): explainable — reasons_json is [{signal,points,reason}].
    score: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    grade: Mapped[str] = mapped_column(String(16), default="cold", server_default="cold")
    reasons_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    next_best_action: Mapped[str] = mapped_column(String(200), default="", server_default="")
    jev_score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Routing (item 7).
    assigned_agent_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("presales_agents.id"), nullable=True, index=True)
    routing_reasons_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PresalesAgent(Base):
    """A routing target: who can take which leads, and how many."""

    __tablename__ = "presales_agents"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    # Comma-separated, lower-case matching keys (e.g. "hindi,english").
    languages: Mapped[str] = mapped_column(String(500), default="", server_default="")
    locations: Mapped[str] = mapped_column(String(1000), default="", server_default="")
    budget_min: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    budget_max: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    capacity: Mapped[int] = mapped_column(Integer, default=50, server_default="50")
    active: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VisitReminder(Base):
    """A queued site-visit reminder. Approval-gated, never dispatched here.

    Lifecycle: ``pending_approval`` -> ``approved_queued`` (a human said
    yes; a future sender may dispatch) or ``cancelled``. There is no
    ``sent`` state in this package because nothing here sends.
    """

    __tablename__ = "visit_reminders"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "visit_id", "offset_minutes", "channel",
            name="uq_visit_reminder_offset"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    visit_id: Mapped[int] = mapped_column(ForeignKey("site_visits.id"), index=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    channel: Mapped[str] = mapped_column(String(32), default="whatsapp", server_default="whatsapp")
    offset_minutes: Mapped[int] = mapped_column(Integer)  # before the slot
    remind_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(
        String(32), default="pending_approval", server_default="pending_approval")
    message_preview: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)


# Buyer's language for the call / WhatsApp reply.
LANGUAGES = ("hi", "hinglish", "en")

# approval_pending -> approved_not_connected | approved_queued |
# rejected; an approved attempt later records an outcome:
# answered | no_answer | busy | failed (recorded by the provider
# webhook / operator, never invented here).
ATTEMPT_STATUSES = (
    "approval_pending", "approved_not_connected", "approved_queued",
    "rejected", "answered", "no_answer", "busy", "failed",
    "fallback_queued",
)
OUTBOUND_KINDS = (
    "whatsapp_reply", "brochure_share", "fallback_message",
    "visit_confirmation",
)
OUTBOUND_STATUSES = (
    "approval_pending", "approved_not_connected", "approved_queued",
    "rejected",
)
SESSION_STATES = (
    "greeting", "qualifying", "brochure_offered", "visit_booking",
    "booked", "handover", "closed",
)


class CallAttempt(Base):
    """One speed-to-lead voice attempt (the attempt log row)."""

    __tablename__ = "presales_call_attempts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key",
                         name="uq_presales_attempt_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    attempt_no: Mapped[int] = mapped_column(Integer, default=1)
    channel: Mapped[str] = mapped_column(String(20), default="voice")
    language: Mapped[str] = mapped_column(String(20), default="hinglish")
    status: Mapped[str] = mapped_column(
        String(32), default="approval_pending", index=True)
    # SLA: enquiry_at is when the enquiry landed, due_at is
    # enquiry_at + sla_target_seconds, seconds_to_queue is how long
    # this attempt took to enter the queue after the enquiry.
    sla_target_seconds: Mapped[int] = mapped_column(Integer, default=60)
    enquiry_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)
    due_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)
    queued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)
    seconds_to_queue: Mapped[float] = mapped_column(Float, default=0.0)
    sla_met: Mapped[bool] = mapped_column(Boolean, default=True)
    provider: Mapped[str] = mapped_column(String(60), default="not_connected")
    detail: Mapped[str] = mapped_column(Text, default="", server_default="")
    idempotency_key: Mapped[str] = mapped_column(String(200), index=True)
    decided_by: Mapped[str] = mapped_column(String(200), default="")
    decided_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow,
        onupdate=utcnow)


class OutboundItem(Base):
    """One queued WhatsApp-side action (reply / brochure / fallback)."""

    __tablename__ = "presales_outbound_queue"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key",
                         name="uq_presales_outbound_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    language: Mapped[str] = mapped_column(String(20), default="hinglish")
    body: Mapped[str] = mapped_column(Text, default="", server_default="")
    brochure_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("presales_brochures.id"), nullable=True)
    property_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("properties.id"), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), default="approval_pending", index=True)
    provider: Mapped[str] = mapped_column(String(60), default="not_connected")
    # Who drafted the body: "gemini" or "template" (honest labelling).
    drafted_by: Mapped[str] = mapped_column(String(20), default="template")
    detail: Mapped[str] = mapped_column(Text, default="", server_default="")
    idempotency_key: Mapped[str] = mapped_column(String(200), index=True)
    decided_by: Mapped[str] = mapped_column(String(200), default="")
    decided_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow,
        onupdate=utcnow)


class Brochure(Base):
    """A brochure asset the tenant registered for a property.

    The WhatsApp agent only shares brochures that exist here; with no
    registered brochure it says so instead of inventing a link.
    """

    __tablename__ = "presales_brochures"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    property_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("properties.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    asset_ref: Mapped[str] = mapped_column(String(1000))
    language: Mapped[str] = mapped_column(String(20), default="en")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)


class WhatsAppSession(Base):
    """Per-lead WhatsApp agent conversation state."""

    __tablename__ = "presales_whatsapp_sessions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "lead_id",
                         name="uq_presales_whatsapp_session"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    language: Mapped[str] = mapped_column(String(20), default="hinglish")
    state: Mapped[str] = mapped_column(String(32), default="greeting")
    last_intent: Mapped[str] = mapped_column(String(40), default="")
    context: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow,
        onupdate=utcnow)


# CRM write-back + dashboard (P4 items 8+9): internal activity log +
# external-CRM outbox; no provider adapter here, nothing is sent.
ACTIVITY_KINDS = ("call", "chat", "outcome", "visit", "note", "status")
OUTBOX_STATUSES = ("queued", "not_connected", "sent", "failed", "dead")


class CrmActivity(Base):
    """One call / chat / outcome / visit / note / status change, per tenant."""

    __tablename__ = "crm_activities"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key",
                         name="uq_crm_activity_idempotency"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    lead_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("leads.id"), nullable=True, index=True)
    agent_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("agents.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)
    channel: Mapped[str] = mapped_column(String(40), default="", server_default="")
    direction: Mapped[str] = mapped_column(String(20), default="", server_default="")
    outcome: Mapped[str] = mapped_column(String(80), default="", server_default="")
    summary: Mapped[str] = mapped_column(Text, default="", server_default="")
    payload: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    idempotency_key: Mapped[str] = mapped_column(String(160))
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)


class CrmOutboxEntry(Base):
    """Write-back queue row for an external CRM; never sent without a provider."""

    __tablename__ = "crm_outbox"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key",
                         name="uq_crm_outbox_idempotency"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    activity_id: Mapped[int] = mapped_column(
        ForeignKey("crm_activities.id"), index=True)
    provider: Mapped[str] = mapped_column(String(60), default="", server_default="")
    status: Mapped[str] = mapped_column(
        String(20), default="not_connected", server_default="not_connected",
        index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_attempt_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)
    external_id: Mapped[str] = mapped_column(String(200), default="", server_default="")
    last_error: Mapped[str] = mapped_column(Text, default="", server_default="")
    payload: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    idempotency_key: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow, onupdate=utcnow)
