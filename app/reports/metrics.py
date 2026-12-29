"""Real tenant-scoped revenue metrics shared by summary and digest.

Every number is counted from tenant-owned rows; nothing is estimated.
A metric whose source is not tracked for the tenant is ``None``
(unknown), never a fabricated 0:

* ``replies`` comes from ``lead_touches.last_reply_at``.  A tenant with
  no touch rows at all has no reply tracking, so replies is ``None``;
  a tenant with touch rows but no replies in the window is a real 0.
  (Only the latest reply per lead is stored, so this counts leads
  whose latest reply fell in the window.)
* Rates with a zero denominator are ``None``.

Window conventions (UTC): leads/replies/visits_booked/
followups_completed count by their event timestamp inside
``[start, end)``; visits_completed/no_show/cancelled count by the
visit's slot day; followups_due and approvals_pending are current
snapshots (open and due now / awaiting decision), not window counts.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..followup import FOLLOWUP_OPEN_STATUSES, FollowUpTask, LeadTouch
from ..followup.service import ensure_task_tables
from ..leads import Lead
from ..models import Approval, Tenant, WorkflowRun
from ..properties import PropertyListing
from ..properties.schema import ensure_tables as _ensure_schema_tables
from ..visits import SiteVisit
from ..visits.service import ensure_tables as _ensure_visit_tables


def ensure_report_tables(db: Session) -> None:
    """Tables/columns the reports read, created/upgraded in place."""
    _ensure_schema_tables(db.get_bind(), [
        Tenant.__table__, Lead.__table__, WorkflowRun.__table__,
        Approval.__table__, PropertyListing.__table__])
    _ensure_visit_tables(db.get_bind())
    ensure_task_tables(db)


def _naive(value: datetime) -> datetime:
    """Naive UTC, matching site_visits/follow_up_tasks storage."""
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _count(db: Session, model: Any, *where: Any) -> int:
    return int(db.scalar(
        select(func.count()).select_from(model).where(*where)) or 0)


def replies_in_window(db: Session, tenant_id: int,
                      start: datetime, end: datetime) -> Optional[int]:
    """Leads whose latest recorded reply is in [start, end), or None."""
    tracked = _count(db, LeadTouch, LeadTouch.tenant_id == tenant_id)
    if tracked == 0:
        return None
    # Compare in Python: stored reply stamps may be naive (SQLite) or
    # aware (PostgreSQL); normalising here judges both the same way.
    stamps = db.scalars(select(LeadTouch.last_reply_at).where(
        LeadTouch.tenant_id == tenant_id,
        LeadTouch.last_reply_at.is_not(None))).all()
    lo, hi = _naive(start), _naive(end)
    return sum(1 for stamp in stamps if lo <= _naive(stamp) < hi)


def window_metrics(db: Session, tenant_id: int,
                   start: datetime, end: datetime) -> Dict[str, Any]:
    """Revenue-loop metrics for [start, end); snapshots noted in docstring."""
    naive_start, naive_end = _naive(start), _naive(end)
    leads = _count(db, Lead, Lead.tenant_id == tenant_id,
                   Lead.created_at >= start, Lead.created_at < end)
    visits_booked = _count(db, SiteVisit, SiteVisit.tenant_id == tenant_id,
                           SiteVisit.created_at >= start,
                           SiteVisit.created_at < end)
    by_status = {
        status: _count(db, SiteVisit, SiteVisit.tenant_id == tenant_id,
                       SiteVisit.status == status,
                       SiteVisit.slot_at >= naive_start,
                       SiteVisit.slot_at < naive_end)
        for status in ("completed", "no_show", "cancelled", "scheduled")
    }
    followups_completed = _count(
        db, FollowUpTask, FollowUpTask.tenant_id == tenant_id,
        FollowUpTask.status == "completed",
        FollowUpTask.completed_at >= naive_start,
        FollowUpTask.completed_at < naive_end)
    followups_due = _count(
        db, FollowUpTask, FollowUpTask.tenant_id == tenant_id,
        FollowUpTask.status.in_(FOLLOWUP_OPEN_STATUSES),
        FollowUpTask.due_at <= _naive(datetime.now(timezone.utc)))
    approvals_pending = _count(
        db, Approval, Approval.tenant_id == tenant_id,
        Approval.status == "pending")
    inventory = {
        status: _count(db, PropertyListing,
                       PropertyListing.tenant_id == tenant_id,
                       PropertyListing.status == status)
        for status in ("active", "archived", "sold")
    }
    decided = by_status["completed"] + by_status["no_show"]
    return {
        "leads": leads,
        "replies": replies_in_window(db, tenant_id, start, end),
        "visits_booked": visits_booked,
        "visits_scheduled": by_status["scheduled"],
        "visits_completed": by_status["completed"],
        "visits_no_show": by_status["no_show"],
        "visits_cancelled": by_status["cancelled"],
        "followups_due": followups_due,
        "followups_completed": followups_completed,
        "approvals_pending": approvals_pending,
        "inventory": inventory,
        "visit_completion_rate": (
            round(by_status["completed"] / decided, 4) if decided else None),
        "lead_to_visit_rate": (
            round(visits_booked / leads, 4) if leads else None),
    }
