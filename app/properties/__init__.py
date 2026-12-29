"""Tenant-scoped property listings (the broker's own inventory).

Columns beyond the original id/tenant/title/area/price/bhk/created_at set
are additive with server defaults, so a pre-existing ``properties`` table
keeps working: ``app.properties.schema.ensure_property_schema`` adds any
missing column in place (SQLite and PostgreSQL) and old rows read back as
``status='active'``.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import utcnow

PROPERTY_STATUSES = ("active", "archived", "sold")


class PropertyListing(Base):
    __tablename__ = "properties"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    # ``area`` is the locality (e.g. "Vijay Nagar"); the API also accepts
    # and returns it as ``locality``.
    area: Mapped[str] = mapped_column(String(120), index=True)
    city: Mapped[str] = mapped_column(
        String(120), default="", server_default="", index=True)
    property_type: Mapped[str] = mapped_column(
        String(60), default="", server_default="")
    price: Mapped[int] = mapped_column(Integer)
    bhk: Mapped[int] = mapped_column(Integer)
    bathrooms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    area_sqft: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    status: Mapped[str] = mapped_column(
        String(20), default="active", server_default="active", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow, onupdate=utcnow)
