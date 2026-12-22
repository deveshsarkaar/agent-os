"""Follow-up scheduling state and persistent follow-up tasks.

``Lead`` (app.leads) carries no last-outbound/reply fields, so the touch
state lives here: one row per (tenant, lead) recording when we last wrote
to the lead and when the lead last replied.  The scheduler in
``app.followup.service`` reads this table; nothing here sends anything.

``FollowUpTask`` is the explicit, persistent task a broker/agent works
from (due at a time, linked to a lead and optionally a site visit).
Creating one never sends a message: any outbound touch still needs the
existing consent/approval path.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import utcnow

FOLLOWUP_STATUSES = ("pending", "due", "completed", "cancelled")
FOLLOWUP_OPEN_STATUSES = ("pending", "due")
FOLLOWUP_CHANNELS = ("whatsapp", "call", "email", "sms", "visit", "other")


class LeadTouch(Base):
    __tablename__ = "lead_touches"
    __table_args__ = (UniqueConstraint("tenant_id", "lead_id", name="uq_lead_touch"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    # Nullable so a reply can be recorded before any outbound is known;
    # the scheduler only considers rows with an outbound timestamp.
    last_outbound_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    last_reply_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class FollowUpTask(Base):
    __tablename__ = "follow_up_tasks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key",
                         name="uq_follow_up_task_idempotency"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    visit_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("site_visits.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(200), default="Follow up")
    note: Mapped[str] = mapped_column(Text, default="", server_default="")
    channel: Mapped[str] = mapped_column(
        String(20), default="whatsapp", server_default="whatsapp")
    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", index=True)
    # Stored as naive UTC (same convention as site_visits.slot_at) so
    # due comparisons behave identically on SQLite and PostgreSQL.
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(160))
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow, onupdate=utcnow)
