"""Follow-up scheduling state.

``Lead`` (app.leads) carries no last-outbound/reply fields, so the touch
state lives here: one row per (tenant, lead) recording when we last wrote
to the lead and when the lead last replied.  The scheduler in
``app.followup.service`` reads this table; nothing here sends anything.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import utcnow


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
