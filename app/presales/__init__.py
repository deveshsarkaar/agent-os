"""Presales intelligence (P3 items 4+7): lead enrichment + automation.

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
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import utcnow

__all__ = ["LeadEnrichment", "PresalesAgent", "VisitReminder"]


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
