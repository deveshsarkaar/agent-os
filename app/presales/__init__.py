"""Presales CRM write-back + sales dashboard (backend only, P4 items 8+9).

Every call, chat and outcome is written first to the internal CRM
activity log (``crm_activities``) and queued for any external CRM in
``crm_outbox``.  No external provider adapter lives here (that is
``app/integrations/**``, outside this ticket's fence): with no provider
injected the outbox honestly reports ``not_connected`` and nothing is
sent anywhere.  The dashboard is a tenant-scoped view-model over the
rows that already exist (leads, site visits, agents, CRM activities);
it invents no numbers and carries explicit empty states.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import utcnow

__all__ = [
    "ACTIVITY_KINDS",
    "OUTBOX_STATUSES",
    "CrmActivity",
    "CrmOutboxEntry",
]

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
