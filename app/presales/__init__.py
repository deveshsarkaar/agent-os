"""Presales speed-to-lead + WhatsApp agent (real-estate presales P1).

Two flows, one rule: nothing here places a call or sends a WhatsApp
message.  Every outbound action is written to a tenant-scoped queue /
attempt log in ``approval_pending`` state and only leaves that state
through an explicit approval; even then a provider that is not
connected reports ``not_connected`` instead of pretending to send.

Tables are additive and created on first use (``service.ensure_tables``,
same pattern as ``app.visits``), so no migration is needed to deploy.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import (Boolean, DateTime, Float, ForeignKey, Integer,
                        String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import utcnow

__all__ = [
    "CallAttempt", "OutboundItem", "Brochure", "WhatsAppSession",
    "LANGUAGES", "ATTEMPT_STATUSES", "OUTBOUND_KINDS", "OUTBOUND_STATUSES",
    "SESSION_STATES",
]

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
