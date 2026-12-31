"""Real-estate journeys: one explicit state machine per persona.

Buyer, seller, landlord, tenant, builder, channel partner and NRI
journeys already live in stored rows (leads, properties, leases,
projects/units, partners, scheduled replies -- M4 #191 plus the lead
pipeline and site visits).  This module does not duplicate those
flows or add a table: it names every state, the transitions the
existing services allow, and the next action for each state, then
reads the current state back from the real row.

No dead ends: every state either lists at least one next action with
an allowed transition, or is an explicit terminal carrying the reason
it ends there.  :func:`validate_no_dead_ends` proves that over the
whole registry and is exercised by the tests.

KPIs are computed from stored rows only.  A rate whose denominator is
zero is ``None`` with an ``empty_reason`` -- never a fabricated 0% or
100%.  Nothing here sends a message, places a call or contacts a
customer; next actions are descriptions for a human/agent queue.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..leads import Lead
from ..leads.status import ALLOWED as LEAD_TRANSITIONS
from ..properties import PropertyListing
from ..visits import SiteVisit
from ..visits.service import ensure_tables as _ensure_visit_tables
from . import (
    BuilderProject, ChannelPartner, Commission, InventoryUnit, Lease,
    PriceSheet, RentInvoice, ScheduledReply,
)
from .common import NotFoundError, ValidationError, ensure_schema, get_row


def _state(next_actions: List[str], transitions: List[str],
           terminal_reason: Optional[str] = None) -> Dict[str, Any]:
    return {"next_actions": next_actions, "transitions": transitions,
            "terminal": terminal_reason is not None,
            "terminal_reason": terminal_reason}


# Transitions mirror the services that own each row (leads.status,
# visits.service, rentals.LEASE_TRANSITIONS, builder.UNIT_TRANSITIONS,
# partners.set_partner_status / COMMISSION_TRANSITIONS, nri replies).
JOURNEYS: Dict[str, Dict[str, Any]] = {
    "buyer": {
        "entity": "lead",
        "states": {
            "new": _state(["queue_first_contact", "mark_lost"],
                          sorted(LEAD_TRANSITIONS["new"])),
            "contacted": _state(["qualify_requirement", "mark_lost"],
                                sorted(LEAD_TRANSITIONS["contacted"])),
            "qualified": _state(["book_site_visit", "open_negotiation",
                                 "mark_lost"],
                                sorted(LEAD_TRANSITIONS["qualified"])),
            "visit_booked": _state(
                ["record_visit_outcome", "open_negotiation", "mark_lost"],
                sorted(LEAD_TRANSITIONS["visit_booked"])),
            "negotiation": _state(["close_won", "mark_lost"],
                                  sorted(LEAD_TRANSITIONS["negotiation"])),
            "won": _state([], [], "deal_closed_won"),
            "lost": _state(["recycle_on_new_launch"], [],
                           "deal_closed_lost"),
        },
    },
    "seller": {
        "entity": "property",
        "states": {
            "listed": _state(["book_site_visit", "mark_sold", "archive"],
                             ["visit_scheduled", "sold", "archived"]),
            "visit_scheduled": _state(
                ["record_visit_outcome", "mark_sold", "archive"],
                ["listed", "sold", "archived"]),
            "sold": _state([], [], "property_sold"),
            "archived": _state(["relist_listing"], ["listed"],
                               "listing_archived_by_owner"),
        },
    },
    "landlord": {
        "entity": "lease",
        "states": {
            "draft": _state(["complete_tenant_verification",
                             "activate_lease", "terminate_lease"],
                            ["active", "terminated"]),
            "active": _state(["collect_rent", "resolve_maintenance",
                              "serve_notice", "end_lease"],
                             ["notice", "ended", "terminated"]),
            "notice": _state(["end_lease", "withdraw_notice"],
                             ["ended", "terminated", "active"]),
            "ended": _state(["relist_for_rent"], [], "lease_ended"),
            "terminated": _state(["relist_for_rent"], [],
                                 "lease_terminated"),
        },
    },
    "tenant": {
        "entity": "lease",
        "states": {
            "not_started": _state(["submit_verification_documents"],
                                  ["in_progress", "verified", "rejected"]),
            "in_progress": _state(["complete_verification"],
                                  ["verified", "rejected"]),
            "verified": _state(["activate_lease"], ["residing"]),
            "rejected": _state(["resubmit_verification_documents"],
                               ["in_progress", "verified"]),
            "residing": _state(["pay_rent", "raise_maintenance",
                                "serve_notice"],
                               ["notice", "ended", "terminated"]),
            "notice": _state(["complete_move_out"],
                             ["ended", "terminated", "residing"]),
            "ended": _state([], [], "tenancy_ended"),
            "terminated": _state([], [], "tenancy_terminated"),
        },
    },
    "builder": {
        "entity": "project",
        "states": {
            "launching": _state(["publish_price_sheet", "add_units",
                                 "start_construction"],
                                ["under_construction", "ready", "archived"]),
            "under_construction": _state(
                ["block_unit", "book_unit", "mark_ready"],
                ["ready", "archived"]),
            "ready": _state(["book_unit", "sell_unit", "archive_project"],
                            ["archived"]),
            "archived": _state([], [], "project_archived"),
        },
    },
    "channel_partner": {
        "entity": "partner",
        "states": {
            "applied": _state(["complete_kyc", "reject_partner"],
                              ["kyc_pending", "approved", "rejected"]),
            "kyc_pending": _state(["approve_partner", "reject_partner"],
                                  ["approved", "rejected"]),
            "approved": _state(["distribute_lead", "pay_commission",
                                "suspend_partner"], ["suspended"]),
            "rejected": _state(["reapply_with_kyc"], ["approved"],
                               "application_rejected"),
            "suspended": _state(["reinstate_partner"], ["approved"],
                                "partner_suspended"),
        },
    },
    "nri": {
        "entity": "scheduled_reply",
        "states": {
            "queued": _state(["wait_for_local_reply_window",
                              "cancel_reply"], ["ready", "cancelled"]),
            "ready": _state(["approve_and_queue_send", "cancel_reply"],
                            ["cancelled"]),
            "cancelled": _state(["queue_new_reply"], [],
                                "reply_cancelled"),
        },
    },
}

JOURNEY_KINDS = tuple(JOURNEYS)


def validate_no_dead_ends() -> List[str]:
    """Every state: next action + transition, or explicit terminal."""
    problems: List[str] = []
    for kind, journey in JOURNEYS.items():
        states = journey["states"]
        for name, state in states.items():
            for target in state["transitions"]:
                if target not in states:
                    problems.append("%s.%s -> unknown %s"
                                    % (kind, name, target))
            if state["terminal"]:
                if not state["terminal_reason"]:
                    problems.append("%s.%s terminal without reason"
                                    % (kind, name))
            elif not state["next_actions"] or not state["transitions"]:
                problems.append("%s.%s is a dead end" % (kind, name))
    return problems


def catalog() -> Dict[str, Any]:
    return {"journeys": {kind: {"entity": j["entity"],
                                "states": j["states"]}
                         for kind, j in JOURNEYS.items()},
            "dead_ends": validate_no_dead_ends()}


def _view(kind: str, entity_id: int, state: str,
          facts: Dict[str, Any]) -> Dict[str, Any]:
    spec = JOURNEYS[kind]["states"].get(state)
    if spec is None:  # stored value outside the registry: say so
        return {"kind": kind, "entity": JOURNEYS[kind]["entity"],
                "entity_id": entity_id, "state": state,
                "terminal": False, "terminal_reason": None,
                "next_actions": ["review_unknown_state"],
                "transitions": [], "facts": facts,
                "warning": "stored_state_not_in_journey_registry"}
    return {"kind": kind, "entity": JOURNEYS[kind]["entity"],
            "entity_id": entity_id, "state": state,
            "terminal": spec["terminal"],
            "terminal_reason": spec["terminal_reason"],
            "next_actions": list(spec["next_actions"]),
            "transitions": list(spec["transitions"]), "facts": facts}


def _count(db: Session, model: Any, *where: Any) -> int:
    return int(db.scalar(select(func.count()).select_from(model)
                         .where(*where)) or 0)


def journey_view(db: Session, tenant_id: int, kind: str,
                 entity_id: int) -> Dict[str, Any]:
    """Current journey state for one stored row (tenant-scoped)."""
    ensure_schema(db)
    _ensure_visit_tables(db.get_bind())
    kind = (kind or "").strip().lower()
    if kind not in JOURNEYS:
        raise ValidationError("unknown journey kind: %s" % kind)
    if kind == "buyer":
        lead = get_row(db, Lead, tenant_id, entity_id, "lead")
        visits = _count(db, SiteVisit, SiteVisit.tenant_id == tenant_id,
                        SiteVisit.lead_id == lead.id)
        return _view(kind, lead.id, lead.status or "new",
                     {"source": lead.source, "budget": lead.budget,
                      "site_visits": visits})
    if kind == "seller":
        prop = get_row(db, PropertyListing, tenant_id, entity_id,
                       "property")
        scheduled = _count(db, SiteVisit,
                           SiteVisit.tenant_id == tenant_id,
                           SiteVisit.property_id == prop.id,
                           SiteVisit.status == "scheduled")
        status = prop.status or "active"
        state = ("visit_scheduled" if status == "active" and scheduled
                 else "listed" if status == "active" else status)
        return _view(kind, prop.id, state,
                     {"price": prop.price, "scheduled_visits": scheduled})
    if kind in ("landlord", "tenant"):
        lease = get_row(db, Lease, tenant_id, entity_id, "lease")
        overdue = _count(db, RentInvoice,
                         RentInvoice.tenant_id == tenant_id,
                         RentInvoice.lease_id == lease.id,
                         RentInvoice.status == "overdue")
        facts = {"lease_status": lease.status,
                 "verification_status": lease.verification_status,
                 "monthly_rent": lease.monthly_rent,
                 "overdue_invoices": overdue}
        if kind == "landlord":
            return _view(kind, lease.id, lease.status, facts)
        if lease.status == "draft":
            state = lease.verification_status or "not_started"
        elif lease.status == "active":
            state = "residing"
        else:
            state = lease.status
        return _view(kind, lease.id, state, facts)
    if kind == "builder":
        project = get_row(db, BuilderProject, tenant_id, entity_id,
                          "project")
        units: Dict[str, int] = {}
        for status, total in db.execute(
                select(InventoryUnit.status, func.count())
                .where(InventoryUnit.tenant_id == tenant_id,
                       InventoryUnit.project_id == project.id)
                .group_by(InventoryUnit.status)).all():
            units[status] = int(total)
        published = _count(db, PriceSheet,
                           PriceSheet.tenant_id == tenant_id,
                           PriceSheet.project_id == project.id,
                           PriceSheet.status == "published")
        return _view(kind, project.id, project.status,
                     {"units_by_status": units,
                      "published_price_sheets": published})
    if kind == "channel_partner":
        partner = get_row(db, ChannelPartner, tenant_id, entity_id,
                          "partner")
        commissions = _count(db, Commission,
                             Commission.tenant_id == tenant_id,
                             Commission.partner_id == partner.id)
        return _view(kind, partner.id, partner.status,
                     {"assignments_count": partner.assignments_count,
                      "commissions": commissions,
                      "rejection_reason": partner.rejection_reason or None})
    reply = get_row(db, ScheduledReply, tenant_id, entity_id,
                    "scheduled reply")
    return _view(kind, reply.id, reply.status,
                 {"timezone": reply.timezone,
                  "local_time": reply.local_time})


def _by_status(db: Session, tenant_id: int, model: Any) -> Dict[str, int]:
    rows = db.execute(
        select(model.status, func.count())
        .where(model.tenant_id == tenant_id)
        .group_by(model.status)).all()
    return {status: int(total) for status, total in rows}


def _rate(numerator: int, denominator: int,
          empty_reason: str) -> Dict[str, Any]:
    if denominator <= 0:
        return {"value": None, "numerator": numerator,
                "denominator": denominator, "empty_reason": empty_reason}
    return {"value": round(numerator / denominator, 4),
            "numerator": numerator, "denominator": denominator,
            "empty_reason": None}


def _sum(db: Session, tenant_id: int, model: Any, column: Any,
         *where: Any) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(column), 0))
                         .where(model.tenant_id == tenant_id, *where))
               or 0)


def journey_kpis(db: Session, tenant_id: int) -> Dict[str, Any]:
    """Per-journey KPIs from stored rows; honest empty states."""
    ensure_schema(db)
    _ensure_visit_tables(db.get_bind())
    leads = _by_status(db, tenant_id, Lead)
    visits = _by_status(db, tenant_id, SiteVisit)
    properties = _by_status(db, tenant_id, PropertyListing)
    leases = _by_status(db, tenant_id, Lease)
    projects = _by_status(db, tenant_id, BuilderProject)
    units = _by_status(db, tenant_id, InventoryUnit)
    partners = _by_status(db, tenant_id, ChannelPartner)
    replies = _by_status(db, tenant_id, ScheduledReply)
    rent_total = _sum(db, tenant_id, RentInvoice, RentInvoice.amount)
    rent_collected = _sum(db, tenant_id, RentInvoice,
                          RentInvoice.paid_amount)
    commission_total = _sum(db, tenant_id, Commission, Commission.amount)
    commission_paid = _sum(db, tenant_id, Commission, Commission.amount,
                           Commission.status == "paid")
    return {
        "buyer": {
            "leads_by_status": leads, "total": sum(leads.values()),
            "win_rate": _rate(leads.get("won", 0),
                              leads.get("won", 0) + leads.get("lost", 0),
                              "no_closed_leads_yet"),
            "visit_completion_rate": _rate(
                visits.get("completed", 0),
                visits.get("completed", 0) + visits.get("no_show", 0),
                "no_finished_visits_yet"),
            "visits_by_status": visits},
        "seller": {
            "properties_by_status": properties,
            "total": sum(properties.values()),
            "sold_rate": _rate(properties.get("sold", 0),
                               sum(properties.values()),
                               "no_listings_yet")},
        "landlord": {
            "leases_by_status": leases, "total": sum(leases.values()),
            "rent_collected": rent_collected, "rent_total": rent_total,
            "collection_rate": _rate(rent_collected, rent_total,
                                     "no_rent_invoices_yet")},
        "tenant": {
            "leases_by_status": leases, "total": sum(leases.values()),
            "active_tenancies": leases.get("active", 0)},
        "builder": {
            "projects_by_status": projects,
            "units_by_status": units,
            "unit_sold_rate": _rate(units.get("sold", 0),
                                    sum(units.values()),
                                    "no_units_yet")},
        "channel_partner": {
            "partners_by_status": partners,
            "total": sum(partners.values()),
            "commission_paid": commission_paid,
            "commission_total": commission_total,
            "commission_paid_rate": _rate(commission_paid,
                                          commission_total,
                                          "no_commissions_yet")},
        "nri": {"replies_by_status": replies,
                "total": sum(replies.values())},
    }


__all__ = ["JOURNEYS", "JOURNEY_KINDS", "catalog", "journey_kpis",
           "journey_view", "validate_no_dead_ends", "NotFoundError"]
