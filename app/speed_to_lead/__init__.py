"""Speed-to-lead chain (2B): intake -> enrich -> score -> route ->
WhatsApp agent queue + voice call queue -> attempt log -> WhatsApp
fallback -> follow-up -> site visit -> calendar hold -> reminders ->
CRM write-back -> sales dashboard view-model.

Queue/interface only.  Every outbound item is approval-gated
(``approval_status="pending"``, ``send_mode="queued_only"``) and is
never sent from here: no real call, WhatsApp message or email.  The
Vapi/Exotel voice adapters and the WhatsApp sender are Instinct's --
this package defines the adapter interface they plug into and
honestly reports ``not_connected`` until then.

Deviation note: LangGraph is not a declared dependency
(``requirements.txt`` carries ``google-genai`` only -- Gemini, no
OpenAI) and there is no ``app/packs/engine.py`` on this base, so the
chain reuses the graph-interface pattern already merged in
``app.presales_nurturing.planner.NurtureGraph`` (#182:
add_node/add_edge/set_entry_point/compile/invoke).  No heavy
dependency added.  Enrichment/scoring are deterministic by default;
an optional Gemini enricher / Jev scorer may be injected by the
caller (Jev contribution capped), but no key is read here.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    DateTime, ForeignKey, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import utcnow

CHAIN_STATUSES = (
    "queued", "attempting", "contacted", "visit_booked",
    "closed_opted_out", "closed_wrong_number", "closed_lost",
)
QUEUE_KINDS = (
    "whatsapp_agent", "voice_call", "whatsapp_fallback", "follow_up",
    "calendar_hold", "reminder", "crm_writeback",
)
QUEUE_STATUSES = ("pending_approval", "approved", "rejected",
                  "done", "cancelled")
ATTEMPT_OUTCOMES = (
    "connected", "interested", "no_answer", "busy", "wrong_number",
    "opted_out", "visit_booked",
)
BANDS = ("hot", "warm", "cold")


class SpeedLead(Base):
    """One speed-to-lead chain per lead (dedupe: one row per lead)."""
    __tablename__ = "stl_leads"
    __table_args__ = (
        UniqueConstraint("tenant_id", "dedupe_key",
                         name="uq_stl_lead_dedupe"),
        UniqueConstraint("tenant_id", "lead_id", name="uq_stl_lead_lead"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"),
                                           index=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    portal_lead_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("re_portal_leads.id"), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(120), default="",
                                        server_default="")
    dedupe_key: Mapped[str] = mapped_column(String(64), index=True)
    enrichment: Mapped[str] = mapped_column(Text, default="{}",
                                            server_default="{}")
    score: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    band: Mapped[str] = mapped_column(String(10), default="cold",
                                      server_default="cold", index=True)
    score_reasons: Mapped[str] = mapped_column(Text, default="[]",
                                               server_default="[]")
    routing: Mapped[str] = mapped_column(Text, default="{}",
                                         server_default="{}")
    status: Mapped[str] = mapped_column(String(30), default="queued",
                                        server_default="queued", index=True)
    sla_due_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)
    first_attempt_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)
    times_seen: Mapped[int] = mapped_column(Integer, default=1,
                                            server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow,
        onupdate=utcnow)


class QueueItem(Base):
    """One approval-gated outbound/ops item.  Never sent from here."""
    __tablename__ = "stl_queue_items"
    __table_args__ = (
        UniqueConstraint("tenant_id", "dedupe_key",
                         name="uq_stl_queue_dedupe"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"),
                                           index=True)
    speed_lead_id: Mapped[int] = mapped_column(
        ForeignKey("stl_leads.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30), index=True)
    channel: Mapped[str] = mapped_column(String(20), default="",
                                         server_default="")
    status: Mapped[str] = mapped_column(
        String(20), default="pending_approval",
        server_default="pending_approval", index=True)
    approval_status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending")
    send_mode: Mapped[str] = mapped_column(
        String(20), default="queued_only", server_default="queued_only")
    adapter_status: Mapped[str] = mapped_column(
        String(30), default="not_connected",
        server_default="not_connected")
    dedupe_key: Mapped[str] = mapped_column(String(160), index=True)
    attempt_no: Mapped[int] = mapped_column(Integer, default=1,
                                            server_default="1")
    payload: Mapped[str] = mapped_column(Text, default="{}",
                                         server_default="{}")
    outcome: Mapped[str] = mapped_column(String(30), default="",
                                         server_default="")
    due_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True)
    decided_by: Mapped[str] = mapped_column(String(200), default="",
                                            server_default="")
    decided_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)
    attempted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow,
        onupdate=utcnow)


STL_TABLES = (SpeedLead, QueueItem)
