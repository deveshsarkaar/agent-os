"""Tenant-scoped site visits.

Properties use the single PropertyListing model from app.properties
(PR #20); this package must not define a second "properties" table.
Property is re-exported as an alias for existing imports.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import utcnow
from ..properties import PropertyListing as Property

__all__ = ["Property", "SiteVisit"]


class SiteVisit(Base):
    __tablename__ = "site_visits"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "lead_id", "property_id", "slot_at",
            name="uq_site_visit_lead_property_slot",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("properties.id"), index=True)
    # Stored as naive UTC (see service._as_naive_utc) so slot equality and
    # day-range queries behave identically on SQLite and other backends.
    slot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
