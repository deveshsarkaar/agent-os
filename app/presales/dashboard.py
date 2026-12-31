"""Sales dashboard view-model: visits, pipeline, agent performance (item 9).

Backend API only -- no UI.  Every number is counted from stored,
tenant-scoped rows (leads, site visits, agents, CRM activities).
Rates are ``None`` when their denominator is zero, and each section
carries an explicit ``empty`` flag + message so a front end can show
an honest empty state instead of a fabricated chart.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..leads import Lead
from ..leads.status import STATUSES
from ..models import Agent
from ..visits import VISIT_STATUSES, SiteVisit
from . import ACTIVITY_KINDS, CrmActivity
from .crm import ensure_tables, sync_status


def _rate(numerator: int, denominator: int) -> Optional[float]:
    if denominator <= 0:
        return None
    return round(numerator / denominator, 4)


def _empty(message: str) -> Dict[str, Any]:
    return {"empty": True, "message": message}


def build_sales_dashboard(db: Session, tenant_id: int, days: int = 30,
                          now: Optional[datetime] = None) -> Dict[str, Any]:
    ensure_tables(db.get_bind())
    days = max(1, min(int(days), 365))
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    start = moment - timedelta(days=days)
    naive_start = start.replace(tzinfo=None)
    naive_moment = moment.replace(tzinfo=None)

    leads = db.scalars(select(Lead).where(
        Lead.tenant_id == tenant_id)).all()
    stages = {status: 0 for status in STATUSES}
    new_in_window = 0
    for lead in leads:
        stages[lead.status if lead.status in stages else "new"] += 1
        created = lead.created_at
        if created is not None and naive_start <= created.replace(
                tzinfo=None) <= naive_moment:
            new_in_window += 1
    pipeline = {
        "stages": [{"stage": status, "count": stages[status]}
                   for status in STATUSES],
        "total": len(leads),
        "new_in_window": new_in_window,
        "won": stages["won"],
        "lost": stages["lost"],
        "win_rate": _rate(stages["won"], stages["won"] + stages["lost"]),
        **(_empty("No leads yet. Pipeline stages will appear once "
                  "enquiries are captured.") if not leads
           else {"empty": False, "message": ""}),
    }

    visits = db.scalars(select(SiteVisit).where(
        SiteVisit.tenant_id == tenant_id)).all()
    by_status = {status: 0 for status in VISIT_STATUSES}
    upcoming = 0
    in_window = 0
    for visit in visits:
        if visit.status in by_status:
            by_status[visit.status] += 1
        slot = visit.slot_at.replace(tzinfo=None) if visit.slot_at else None
        if visit.status == "scheduled" and slot is not None \
                and slot >= naive_moment:
            upcoming += 1
        created = visit.created_at
        if created is not None and naive_start <= created.replace(
                tzinfo=None) <= naive_moment:
            in_window += 1
    decided = by_status["completed"] + by_status["no_show"]
    visit_section = {
        "by_status": by_status,
        "total": len(visits),
        "booked_in_window": in_window,
        "upcoming": upcoming,
        "completion_rate": _rate(by_status["completed"], decided),
        "no_show_rate": _rate(by_status["no_show"], decided),
        **(_empty("No site visits yet. Booked visits and their outcomes "
                  "will appear here.") if not visits
           else {"empty": False, "message": ""}),
    }

    activities = db.scalars(select(CrmActivity).where(
        CrmActivity.tenant_id == tenant_id)).all()
    agents = db.scalars(select(Agent).where(
        Agent.tenant_id == tenant_id).order_by(Agent.id)).all()
    per_agent: Dict[int, Dict[str, Any]] = {}
    for agent in agents:
        row = {"agent_id": agent.id, "name": agent.name,
               "department": agent.department, "activities": 0,
               "outcomes": 0, "last_activity_at": None}
        for kind in ACTIVITY_KINDS:
            row[kind + "s" if kind != "status" else "status_changes"] = 0
        per_agent[agent.id] = row
    unattributed = 0
    for activity in activities:
        occurred = activity.occurred_at
        if occurred is not None and not (
                naive_start <= occurred.replace(tzinfo=None) <= naive_moment):
            continue
        row = per_agent.get(activity.agent_id) \
            if activity.agent_id is not None else None
        if row is None:
            unattributed += 1
            continue
        row["activities"] += 1
        key = activity.kind + "s" if activity.kind != "status" \
            else "status_changes"
        if key in row:
            row[key] += 1
        if activity.outcome:
            row["outcomes"] += 1
        stamp = occurred.isoformat() if occurred else None
        if stamp and (row["last_activity_at"] is None
                      or stamp > row["last_activity_at"]):
            row["last_activity_at"] = stamp
    agent_rows = sorted(per_agent.values(),
                        key=lambda r: (-r["activities"], r["agent_id"]))
    performance = {
        "agents": agent_rows,
        "unattributed_activities": unattributed,
        **(_empty("No agents yet. Per-agent calls, chats and outcomes "
                  "will appear here.") if not agents
           else {"empty": False, "message": ""}),
    }

    return {
        "tenant_id": tenant_id,
        "window_days": days,
        "generated_at": moment.isoformat(),
        "pipeline": pipeline,
        "site_visits": visit_section,
        "agent_performance": performance,
        "crm_sync": sync_status(db, tenant_id),
        "empty": not leads and not visits and not agents,
    }
