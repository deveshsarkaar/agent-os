"""Reports summary + top services: counted from stored rows, tenant scoped.

A metric the platform does not track is ``null``, never a made-up zero:
replies come from ``lead_touches.last_reply_at`` when the tenant has
touch tracking, else from run payloads recording
``first_reply_seconds``; null when neither source exists.  cost_per_lead
only when usage records exist for the window.  Revenue-loop totals
(visits by outcome, follow-ups, inventory, rates) come from
app.reports.metrics; ``days``/``series`` are the daily series and
``window_days`` its length.  ``previous`` is the same-length prior
window; its snapshot fields (followups_due) still describe now.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import Base, engine
from ..leads import Lead
from ..models import Approval, Meeting, Tenant, UsageRecord, WorkflowRun
from ..packs import PackError, default_pack, load_pack
from ..followup import FollowUpTask
from ..visits import SiteVisit
from .metrics import ensure_report_tables, window_metrics

# Workflow keys whose work belongs to a differently-named department.
WORKFLOW_DEPARTMENT = {"lead_response": "leads"}


def _window(days: int, today: Optional[date] = None) -> Tuple[datetime, datetime]:
    today = today or datetime.now(timezone.utc).date()
    start_day = today - timedelta(days=days - 1)
    start = datetime.combine(start_day, time.min, tzinfo=timezone.utc)
    return start, start + timedelta(days=days)


def _count(db: Session, model: Any, tenant_id: int, column: Any,
           start: datetime, end: datetime, *extra: Any) -> int:
    return int(db.scalar(
        select(func.count()).select_from(model).where(
            model.tenant_id == tenant_id, column >= start, column < end,
            *extra)) or 0)


def _totals(db: Session, tenant_id: int, start: datetime,
            end: datetime) -> Dict[str, Any]:
    leads = _count(db, Lead, tenant_id, Lead.created_at, start, end)
    visits = _count(db, SiteVisit, tenant_id, SiteVisit.created_at, start, end)
    meetings = _count(db, Meeting, tenant_id, Meeting.started_at, start, end)

    runs = db.scalars(select(WorkflowRun).where(
        WorkflowRun.tenant_id == tenant_id,
        WorkflowRun.created_at >= start,
        WorkflowRun.created_at < end)).all()
    replies: Optional[int] = None
    for run in runs:
        try:
            payload = json.loads(run.payload or "{}")
        except (TypeError, ValueError):
            payload = {}
        if isinstance(payload.get("first_reply_seconds"), (int, float)):
            replies = (replies or 0) + 1

    usage = db.scalars(select(UsageRecord).where(
        UsageRecord.tenant_id == tenant_id,
        UsageRecord.created_at >= start,
        UsageRecord.created_at < end)).all()
    cost_per_lead: Optional[float] = None
    if usage and leads:
        cost_per_lead = sum(u.cost_micros for u in usage) / 1_000_000 / leads

    revenue = window_metrics(db, tenant_id, start, end)
    if revenue["replies"] is not None:
        replies = revenue["replies"]
    merged_totals = dict(revenue)
    merged_totals.update({
        "leads": leads, "replies": replies, "visits": visits,
        "meetings": meetings, "cost_per_lead": cost_per_lead})
    return merged_totals


def _daily(db: Session, model: Any, tenant_id: int,
           start: datetime, end: datetime) -> Dict[str, int]:
    rows = db.execute(
        select(func.date(model.created_at), func.count())
        .where(model.tenant_id == tenant_id,
               model.created_at >= start, model.created_at < end)
        .group_by(func.date(model.created_at))).all()
    return {str(day): int(count) for day, count in rows}


def build_summary(db: Session, tenant_id: int, days: int = 7,
                  now: Optional[datetime] = None) -> Dict[str, Any]:
    ensure_report_tables(db)
    days = max(1, int(days))
    start, end = _window(days, today=now.date() if now else None)
    prev_start, prev_end = start - timedelta(days=days), start
    leads = _daily(db, Lead, tenant_id, start, end)
    runs = _daily(db, WorkflowRun, tenant_id, start, end)
    approvals = _daily(db, Approval, tenant_id, start, end)
    naive_start = start.replace(tzinfo=None)
    naive_end = end.replace(tzinfo=None)
    visits_booked = _daily(db, SiteVisit, tenant_id, start, end)
    followups_completed: Dict[str, int] = {}
    for stamp in db.scalars(select(FollowUpTask.completed_at).where(
            FollowUpTask.tenant_id == tenant_id,
            FollowUpTask.completed_at >= naive_start,
            FollowUpTask.completed_at < naive_end)).all():
        if stamp is not None:
            key = stamp.date().isoformat()
            followups_completed[key] = followups_completed.get(key, 0) + 1
    series: List[Dict[str, Any]] = []
    for offset in range(days):
        day = (start.date() + timedelta(days=offset)).isoformat()
        series.append({"date": day, "leads": leads.get(day, 0),
                       "runs": runs.get(day, 0),
                       "approvals": approvals.get(day, 0),
                       "visits_booked": visits_booked.get(day, 0),
                       "followups_completed":
                           followups_completed.get(day, 0)})
    return {"tenant_id": tenant_id, "window_days": days, "days": series,
            "series": series,
            "totals": _totals(db, tenant_id, start, end),
            "previous": _totals(db, tenant_id, prev_start, prev_end)}


def build_top_services(db: Session, tenant_id: int,
                       days: int = 30) -> Dict[str, Any]:
    """Pack departments ranked by real work: leads for the leads desk,
    workflow runs attributed to every other department."""
    Base.metadata.create_all(bind=engine, tables=[Lead.__table__])
    tenant = db.get(Tenant, tenant_id)
    pack_key = (tenant.pack_key if tenant else "") or default_pack()
    try:
        pack = load_pack(pack_key)
    except PackError:
        pack = load_pack(default_pack())
    start, end = _window(days)

    run_counts: Dict[str, int] = {}
    for run in db.scalars(select(WorkflowRun).where(
            WorkflowRun.tenant_id == tenant_id,
            WorkflowRun.created_at >= start,
            WorkflowRun.created_at < end)).all():
        department = WORKFLOW_DEPARTMENT.get(run.workflow_key, run.workflow_key)
        try:
            payload = json.loads(run.payload or "{}")
        except (TypeError, ValueError):
            payload = {}
        if isinstance(payload.get("department"), str) and payload["department"]:
            department = payload["department"]
        run_counts[department] = run_counts.get(department, 0) + 1
    lead_count = _count(db, Lead, tenant_id, Lead.created_at, start, end)

    services = []
    for dept in pack["departments"]:
        key = dept["key"]
        count = lead_count if key == "leads" else run_counts.get(key, 0)
        services.append({"name": dept["name"], "department_key": key,
                         "count": count})
    services.sort(key=lambda row: (-row["count"], row["name"]))
    return {"tenant_id": tenant_id, "window_days": days, "services": services}
