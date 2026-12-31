"""Real-estate deep flows (M4): builder inventory, channel partners,
rentals/property management, NRI desk and portal lead intake.

Every table is tenant-scoped (``tenant_id`` on each row, explicit tenant
predicate on every query in the service modules, Postgres RLS via
``app.db.RLS_TENANT_TABLES``).  Tables are additive only; creation and
missing-column upgrades go through :func:`app.realestate.common.ensure_schema`
(the same idempotent pattern as ``app.properties.schema``), and the
migration runner's ``create_all`` picks them up because this package is
imported from ``app.models``.

Money is integer rupees; percentages are integer basis points
(100 bps = 1%) so no float ever touches a price, commission or rent.
Calendar dates are stored as ISO ``YYYY-MM-DD`` strings (validated on
write); timestamps are timezone-aware UTC datetimes.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import utcnow

PROJECT_STATUSES = ("launching", "under_construction", "ready", "archived")
UNIT_STATUSES = ("available", "blocked", "booked", "sold", "archived")
PRICE_SHEET_STATUSES = ("draft", "published", "superseded")
PARTNER_STATUSES = ("applied", "kyc_pending", "approved", "rejected", "suspended")
COMMISSION_STATUSES = ("accrued", "invoiced", "due", "paid", "cancelled")
LEASE_STATUSES = ("draft", "active", "notice", "ended", "terminated")
VERIFICATION_STATUSES = ("not_started", "in_progress", "verified", "rejected")
VERIFICATION_ITEMS = (
    "id_proof", "address_proof", "income_proof",
    "police_verification", "references", "photo",
)
VERIFICATION_ITEM_STATUSES = ("pending", "received", "verified", "rejected", "waived")
RENT_STATUSES = ("scheduled", "due", "partial", "paid", "overdue", "waived")
MAINTENANCE_CATEGORIES = (
    "plumbing", "electrical", "appliance", "structural",
    "cleaning", "painting", "security", "other",
)
MAINTENANCE_PRIORITIES = ("low", "normal", "high", "urgent")
MAINTENANCE_STATUSES = (
    "open", "assigned", "in_progress", "resolved", "closed", "cancelled",
)
REMINDER_KINDS = ("commission", "rent")
REMINDER_STATUSES = ("pending", "done", "cancelled")
REPLY_STATUSES = ("queued", "ready", "cancelled")
PORTAL_LEAD_STATUSES = ("new", "merged")


def _tenant_fk() -> Mapped[int]:
    return mapped_column(ForeignKey("tenants.id"), index=True)


class BuilderProject(Base):
    __tablename__ = "re_projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = _tenant_fk()
    builder_name: Mapped[str] = mapped_column(String(200))
    name: Mapped[str] = mapped_column(String(200), index=True)
    city: Mapped[str] = mapped_column(String(120), default="", server_default="")
    locality: Mapped[str] = mapped_column(String(120), default="", server_default="")
    rera_id: Mapped[str] = mapped_column(String(80), default="", server_default="")
    status: Mapped[str] = mapped_column(
        String(30), default="launching", server_default="launching", index=True)
    possession_date: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow, onupdate=utcnow)


class InventoryUnit(Base):
    __tablename__ = "re_units"
    __table_args__ = (
        UniqueConstraint("tenant_id", "project_id", "unit_code",
                         name="uq_re_unit_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = _tenant_fk()
    project_id: Mapped[int] = mapped_column(ForeignKey("re_projects.id"), index=True)
    unit_code: Mapped[str] = mapped_column(String(60))
    tower: Mapped[str] = mapped_column(String(60), default="", server_default="")
    floor: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    bhk: Mapped[int] = mapped_column(Integer)
    carpet_sqft: Mapped[int] = mapped_column(Integer)
    facing: Mapped[str] = mapped_column(String(30), default="", server_default="")
    status: Mapped[str] = mapped_column(
        String(20), default="available", server_default="available", index=True)
    # Optional asking-price override; a price-sheet quote uses it instead
    # of carpet*rate + floor-rise when set (charges/GST still apply).
    base_price: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow, onupdate=utcnow)


class PriceSheet(Base):
    __tablename__ = "re_price_sheets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "project_id", "version",
                         name="uq_re_price_sheet_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = _tenant_fk()
    project_id: Mapped[int] = mapped_column(ForeignKey("re_projects.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(
        String(20), default="draft", server_default="draft", index=True)
    effective_from: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    base_rate_per_sqft: Mapped[int] = mapped_column(Integer)
    floor_rise_per_floor: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0")
    plc_amount: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    clubhouse_amount: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    parking_amount: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    gst_bps: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow, onupdate=utcnow)


class ChannelPartner(Base):
    __tablename__ = "re_channel_partners"
    __table_args__ = (
        UniqueConstraint("tenant_id", "phone", name="uq_re_partner_phone"),
        UniqueConstraint("tenant_id", "email", name="uq_re_partner_email"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = _tenant_fk()
    name: Mapped[str] = mapped_column(String(200))
    firm_name: Mapped[str] = mapped_column(String(200), default="", server_default="")
    phone: Mapped[str] = mapped_column(String(20), index=True)
    email: Mapped[Optional[str]] = mapped_column(String(320), nullable=True, index=True)
    city: Mapped[str] = mapped_column(String(120), default="", server_default="")
    # JSON list of "city" or "city:locality" strings, lower-cased.
    territories: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    rera_agent_id: Mapped[str] = mapped_column(String(80), default="", server_default="")
    # KYC: only last-4 fragments are stored, never full PAN/bank numbers.
    pan_last4: Mapped[str] = mapped_column(String(4), default="", server_default="")
    id_proof_type: Mapped[str] = mapped_column(String(40), default="", server_default="")
    id_proof_last4: Mapped[str] = mapped_column(String(4), default="", server_default="")
    bank_account_last4: Mapped[str] = mapped_column(
        String(4), default="", server_default="")
    ifsc: Mapped[str] = mapped_column(String(11), default="", server_default="")
    gstin: Mapped[str] = mapped_column(String(15), default="", server_default="")
    agreement_signed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0")
    status: Mapped[str] = mapped_column(
        String(20), default="applied", server_default="applied", index=True)
    commission_bps: Mapped[int] = mapped_column(Integer, default=200, server_default="200")
    max_active_leads: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    assignments_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_assigned_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)
    rejection_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    approved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow, onupdate=utcnow)


class LeadAssignment(Base):
    """Audit row for every lead-distribution decision (incl. reassign)."""
    __tablename__ = "re_lead_assignments"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = _tenant_fk()
    lead_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("leads.id"), nullable=True, index=True)
    lead_ref: Mapped[str] = mapped_column(String(120), default="", server_default="")
    partner_id: Mapped[int] = mapped_column(
        ForeignKey("re_channel_partners.id"), index=True)
    previous_partner_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("re_channel_partners.id"), nullable=True)
    rule: Mapped[str] = mapped_column(String(30))  # territory|round_robin|manual|reassign
    city: Mapped[str] = mapped_column(String(120), default="", server_default="")
    locality: Mapped[str] = mapped_column(String(120), default="", server_default="")
    reason: Mapped[str] = mapped_column(String(300), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Commission(Base):
    __tablename__ = "re_commissions"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = _tenant_fk()
    partner_id: Mapped[int] = mapped_column(
        ForeignKey("re_channel_partners.id"), index=True)
    project_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("re_projects.id"), nullable=True, index=True)
    unit_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("re_units.id"), nullable=True)
    deal_ref: Mapped[str] = mapped_column(String(120), default="", server_default="")
    sale_value: Mapped[int] = mapped_column(Integer)
    commission_bps: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(Integer)
    tds_bps: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    net_amount: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(
        String(20), default="accrued", server_default="accrued", index=True)
    due_date: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    invoiced_date: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    paid_date: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow, onupdate=utcnow)


class Reminder(Base):
    """A generated reminder (commission/rent).  Generation only -- the
    sending channel is deliberately out of scope; a sender consumes
    ``due_reminders`` and marks rows done."""
    __tablename__ = "re_reminders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "kind", "entity_id", "offset_days",
                         name="uq_re_reminder_offset"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = _tenant_fk()
    kind: Mapped[str] = mapped_column(String(20), index=True)
    entity_id: Mapped[int] = mapped_column(Integer, index=True)
    recipient_ref: Mapped[str] = mapped_column(String(200), default="", server_default="")
    due_date: Mapped[str] = mapped_column(String(10))
    remind_on: Mapped[str] = mapped_column(String(10), index=True)
    offset_days: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", index=True)
    message: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Lease(Base):
    __tablename__ = "re_leases"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = _tenant_fk()
    property_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("properties.id"), nullable=True, index=True)
    property_ref: Mapped[str] = mapped_column(String(200))
    landlord_name: Mapped[str] = mapped_column(String(200), default="", server_default="")
    tenant_name: Mapped[str] = mapped_column(String(200))
    tenant_phone: Mapped[str] = mapped_column(String(20), default="", server_default="")
    tenant_email: Mapped[Optional[str]] = mapped_column(String(320), nullable=True)
    monthly_rent: Mapped[int] = mapped_column(Integer)
    deposit: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    start_date: Mapped[str] = mapped_column(String(10))
    end_date: Mapped[str] = mapped_column(String(10))
    rent_due_day: Mapped[int] = mapped_column(Integer, default=5, server_default="5")
    escalation_bps: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    status: Mapped[str] = mapped_column(
        String(20), default="draft", server_default="draft", index=True)
    verification_status: Mapped[str] = mapped_column(
        String(20), default="not_started", server_default="not_started", index=True)
    # JSON object item -> status, see VERIFICATION_ITEMS.
    verification: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow, onupdate=utcnow)


class RentInvoice(Base):
    __tablename__ = "re_rent_invoices"
    __table_args__ = (
        UniqueConstraint("tenant_id", "lease_id", "period",
                         name="uq_re_rent_period"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = _tenant_fk()
    lease_id: Mapped[int] = mapped_column(ForeignKey("re_leases.id"), index=True)
    period: Mapped[str] = mapped_column(String(7), index=True)  # YYYY-MM
    due_date: Mapped[str] = mapped_column(String(10), index=True)
    amount: Mapped[int] = mapped_column(Integer)
    paid_amount: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    paid_date: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), default="scheduled", server_default="scheduled", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow, onupdate=utcnow)


class MaintenanceTicket(Base):
    __tablename__ = "re_maintenance_tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = _tenant_fk()
    lease_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("re_leases.id"), nullable=True, index=True)
    property_ref: Mapped[str] = mapped_column(String(200), default="", server_default="")
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    category: Mapped[str] = mapped_column(
        String(30), default="other", server_default="other", index=True)
    priority: Mapped[str] = mapped_column(
        String(20), default="normal", server_default="normal", index=True)
    status: Mapped[str] = mapped_column(
        String(20), default="open", server_default="open", index=True)
    reported_by: Mapped[str] = mapped_column(String(200), default="", server_default="")
    assignee: Mapped[str] = mapped_column(String(200), default="", server_default="")
    sla_hours: Mapped[int] = mapped_column(Integer, default=72, server_default="72")
    sla_due_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)
    resolution_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    cost_amount: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow, onupdate=utcnow)


class ScheduledReply(Base):
    """NRI-desk reply queued for the contact's local reply window.
    Queue/generation only; nothing is sent from here."""
    __tablename__ = "re_scheduled_replies"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key",
                         name="uq_re_reply_idem"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = _tenant_fk()
    lead_ref: Mapped[str] = mapped_column(String(120), default="", server_default="")
    name: Mapped[str] = mapped_column(String(200), default="", server_default="")
    phone: Mapped[str] = mapped_column(String(20), default="", server_default="")
    timezone: Mapped[str] = mapped_column(String(60))
    message: Mapped[str] = mapped_column(Text, default="", server_default="")
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    local_time: Mapped[str] = mapped_column(String(40), default="", server_default="")
    status: Mapped[str] = mapped_column(
        String(20), default="queued", server_default="queued", index=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PortalLead(Base):
    """One canonical portal enquiry after dedupe/merge (see portal_intake)."""
    __tablename__ = "re_portal_leads"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = _tenant_fk()
    source: Mapped[str] = mapped_column(String(40), index=True)
    channel: Mapped[str] = mapped_column(String(20), default="webhook",
                                         server_default="webhook")
    external_lead_id: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True, index=True)
    name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(20), nullable=True, index=True)
    email: Mapped[Optional[str]] = mapped_column(String(320), nullable=True, index=True)
    property_ref: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    property_type: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    configuration: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    locality: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    city: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    budget_min: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    budget_max: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(64), index=True)
    dedupe_basis: Mapped[str] = mapped_column(String(20), default="", server_default="")
    status: Mapped[str] = mapped_column(
        String(20), default="new", server_default="new", index=True)
    merged_into_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("re_portal_leads.id"), nullable=True)
    lead_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("leads.id"), nullable=True, index=True)
    times_seen: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    received_at: Mapped[str] = mapped_column(String(40), default="", server_default="")
    last_seen_at: Mapped[str] = mapped_column(String(40), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow, onupdate=utcnow)


class PortalIntakeEvent(Base):
    """Audit of every portal delivery: created, merged, or conflict-merged."""
    __tablename__ = "re_portal_intake_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = _tenant_fk()
    portal_lead_id: Mapped[int] = mapped_column(
        ForeignKey("re_portal_leads.id"), index=True)
    source: Mapped[str] = mapped_column(String(40))
    channel: Mapped[str] = mapped_column(String(20), default="webhook",
                                         server_default="webhook")
    external_lead_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    action: Mapped[str] = mapped_column(String(30))  # created|merged|conflict_merged
    dedupe_basis: Mapped[str] = mapped_column(String(20), default="", server_default="")
    note: Mapped[str] = mapped_column(String(300), default="", server_default="")
    received_at: Mapped[str] = mapped_column(String(40), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


REALESTATE_TABLES = (
    BuilderProject, InventoryUnit, PriceSheet, ChannelPartner, LeadAssignment,
    Commission, Reminder, Lease, RentInvoice, MaintenanceTicket,
    ScheduledReply, PortalLead, PortalIntakeEvent,
)
