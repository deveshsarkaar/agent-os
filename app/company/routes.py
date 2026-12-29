"""GET /api/company/overview — every number counted from DB rows.

Revenue is the summed budget of leads won in the window (null when no
won lead carries a budget — never invented). Campaigns are workflow
runs grouped by workflow/status. Recent activity merges leads, runs
and approvals. Tenant scoped; demo-read allowed like /api/bootstrap.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..demo.real_estate import company_profile
from ..leads import Lead
from ..models import Agent, Approval, Tenant, WorkflowRun
from ..orchestrator import enqueue
from ..security import demo_read_tenant_id
from ..workflows import real_estate_workforce
from ..workflows.it_workforce import DEPARTMENT_WORKFLOWS, register
from ..workflows.real_estate_workforce import (
    DEPARTMENT_WORKFLOWS as RE_WORKFLOWS, WORKFLOW_LABELS as RE_WORKFLOW_LABELS,
)
from .structure import department_catalog
from .workforce import build_workforce, dispatch_payload

register()
real_estate_workforce.register()

router = APIRouter(prefix="/api/company", tags=["company"])

QUICK_ACTIONS = [
    {"key": "research_leads", "label": "Research leads"},
    {"key": "send_outreach", "label": "Send outreach"},
    {"key": "book_call", "label": "Book a call"},
    {"key": "create_proposal", "label": "Create proposal"},
    {"key": "create_content", "label": "Create content"},
]


def _growth(current: float, previous: float) -> Optional[float]:
    if not previous:
        return None
    return round((current - previous) / previous * 100, 1)


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


WORKFLOW_LABELS = {
    "it_lead_research": "IT Lead Research",
    "it_outreach": "IT Outreach",
    "it_calling": "IT Calling",
    "it_sales": "IT Sales",
    "it_content": "IT Content",
}
WORKFLOW_LABELS.update(RE_WORKFLOW_LABELS)
RUN_STATUS_WORDS = {
    "running": "run in progress",
    "queued": "run queued",
    "completed": "run completed",
    "failed": "run failed",
}


def _workflow_label(key: str) -> str:
    if key in WORKFLOW_LABELS:
        return WORKFLOW_LABELS[key]
    return key.replace("_", " ").strip().title()


def _run_activity_title(key: str, status: str) -> str:
    label = _workflow_label(key)
    state = RUN_STATUS_WORDS.get(status, "run %s" % status)
    return "%s %s" % (label, state)


def _workflow_department(key: str) -> str:
    """Department that owns a workflow run, for activity tags."""
    for mapping in (DEPARTMENT_WORKFLOWS, RE_WORKFLOWS):
        for department, (workflow_key, _steps) in mapping.items():
            if key == workflow_key or key.startswith(workflow_key + "_"):
                return department
    lowered = (key or "").lower()
    if "lead_research" in lowered or "research" in lowered:
        return "lead_research"
    if "outreach" in lowered:
        return "outreach"
    if "call" in lowered:
        return "calling"
    if "content" in lowered:
        return "content"
    return "sales"


def build_overview(db: Session, tenant_id: int, days: int = 30) -> Dict[str, Any]:
    tenant = db.get(Tenant, tenant_id)
    now = datetime.now(timezone.utc)
    today = now.date()
    start_day = today - timedelta(days=days - 1)
    start = datetime(start_day.year, start_day.month, start_day.day,
                     tzinfo=timezone.utc)
    prev_start = start - timedelta(days=days)

    agents = db.scalars(select(Agent).where(
        Agent.tenant_id == tenant_id)).all()
    catalog = department_catalog(tenant, agents)
    departments: List[Dict[str, Any]] = []
    known = {key for key, _name, _count in catalog}
    for key, name, _expected in catalog:
        rows = [a for a in agents if a.department == key]
        departments.append({
            "key": key, "name": name, "count": len(rows),
            "online": sum(1 for a in rows if a.status != "offline"),
            "working": sum(1 for a in rows
                           if a.status in ("working", "busy", "running")),
        })
    for key in sorted({a.department for a in agents} - known):
        rows = [a for a in agents if a.department == key]
        departments.append({
            "key": key, "name": key.replace("_", " ").title(),
            "count": len(rows),
            "online": sum(1 for a in rows if a.status != "offline"),
            "working": sum(1 for a in rows
                           if a.status in ("working", "busy", "running")),
        })

    leads = db.scalars(select(Lead).where(
        Lead.tenant_id == tenant_id, Lead.created_at >= prev_start)).all()
    current = [lead for lead in leads
               if (_aware(lead.created_at) or now) >= start]
    previous = [lead for lead in leads
                if (_aware(lead.created_at) or now) < start]
    by_day = {str(func_day): 0 for func_day in
              [start_day + timedelta(days=i) for i in range(days)]}
    for lead in current:
        day = str((_aware(lead.created_at) or now).date())
        if day in by_day:
            by_day[day] += 1

    def revenue(rows: List[Lead]) -> Optional[float]:
        won = [lead.budget for lead in rows
               if lead.status == "won" and lead.budget]
        return float(sum(won)) if won else None

    revenue_now, revenue_prev = revenue(current), revenue(previous)

    runs = db.scalars(select(WorkflowRun).where(
        WorkflowRun.tenant_id == tenant_id,
        WorkflowRun.created_at >= start)
        .order_by(WorkflowRun.created_at.desc())).all()
    campaign_rows: Dict[tuple, Dict[str, Any]] = {}
    for run in runs:
        if "campaign" not in run.workflow_key and \
                "outreach" not in run.workflow_key:
            continue
        channel = ""
        try:
            channel = (json.loads(run.payload or "{}")
                       .get("lead", {}).get("channel", ""))
        except (ValueError, AttributeError):
            channel = ""
        key = (run.workflow_key, run.status, channel)
        item = campaign_rows.setdefault(key, {
            "name": _workflow_label(run.workflow_key),
            "status": run.status, "channel": channel or "outreach",
            "sent": 0, "replied": None})
        item["sent"] += 1
    items = list(campaign_rows.values())

    real_estate = bool(tenant and tenant.pack_key == "real_estate")
    lead_department = "leads" if real_estate else "lead_research"
    approval_department = "crm" if real_estate else "sales"
    activity: List[Dict[str, Any]] = []
    for lead in sorted(current, key=lambda x: _aware(x.created_at) or now,
                       reverse=True)[:10]:
        created = _aware(lead.created_at)
        activity.append({
            "kind": "lead", "title": "New lead: %s" % lead.name,
            "department": lead_department,
            "ago_minutes": int((now - created).total_seconds() // 60)
            if created else None,
            "created_at": created.isoformat() if created else None})
    for run in runs[:10]:
        created = _aware(run.created_at)
        activity.append({
            "kind": run.workflow_key,
            "title": _run_activity_title(run.workflow_key, run.status),
            "department": _workflow_department(run.workflow_key),
            "ago_minutes": int((now - created).total_seconds() // 60)
            if created else None,
            "created_at": created.isoformat() if created else None})
    approvals = db.scalars(select(Approval).where(
        Approval.tenant_id == tenant_id, Approval.created_at >= start)
        .order_by(Approval.created_at.desc()).limit(10)).all()
    for approval in approvals:
        created = _aware(approval.created_at)
        activity.append({
            "kind": "approval",
            "title": approval.reason or "Approval %s" % approval.status,
            "department": approval_department,
            "ago_minutes": int((now - created).total_seconds() // 60)
            if created else None,
            "created_at": created.isoformat() if created else None})
    activity.sort(key=lambda row: row["created_at"] or "", reverse=True)

    return {
        "company": company_profile(tenant),
        "departments": departments,
        "business": {
            "revenue_amount": revenue_now,
            "revenue_currency": "INR",
            "revenue_label": "Revenue (won deals)",
            "revenue_growth_pct": _growth(revenue_now or 0,
                                          revenue_prev or 0)
            if revenue_now is not None else None,
            "leads_total": len(current),
            "leads_growth_pct": _growth(len(current), len(previous)),
            "leads_by_day": [{"date": day, "count": by_day[day]}
                             for day in sorted(by_day)],
        },
        "campaigns": {
            "active_count": sum(1 for item in items
                                if item["status"] in ("running", "queued")),
            "running_count": sum(1 for item in items
                                 if item["status"] == "running"),
            "items": items,
        },
        "recent_activity": activity[:10],
        "quick_actions": QUICK_ACTIONS,
    }


def _requested_pack(pack: Optional[str], x_pack: str) -> Optional[str]:
    """?pack= wins over X-Pack (same contract as the demo reads)."""
    from ..demo.industries import resolve_requested_pack
    return resolve_requested_pack(pack, x_pack)


@router.get("/overview")
def overview(days: int = Query(default=30, ge=1, le=365),
             pack: Optional[str] = Query(default=None),
             x_pack: str = Header(default="", alias="X-Pack"),
             tenant_id: int = Depends(demo_read_tenant_id),
             db: Session = Depends(get_db)) -> Dict[str, Any]:
    pack_key = _requested_pack(pack, x_pack)
    if pack_key is not None:
        from .pack_surface import UnknownPackError, pack_overview
        try:
            return pack_overview(db, pack_key, days)
        except UnknownPackError:
            raise HTTPException(status_code=404,
                                detail="unknown pack: %s" % pack_key)
    return build_overview(db, tenant_id, days)


@router.get("/workforce")
def workforce(limit: int = Query(default=200, ge=1, le=1000),
              pack: Optional[str] = Query(default=None),
              x_pack: str = Header(default="", alias="X-Pack"),
              tenant_id: int = Depends(demo_read_tenant_id),
              db: Session = Depends(get_db)) -> Dict[str, Any]:
    pack_key = _requested_pack(pack, x_pack)
    if pack_key is not None:
        from .pack_surface import UnknownPackError, pack_workforce
        try:
            return pack_workforce(db, pack_key, limit)
        except UnknownPackError:
            raise HTTPException(status_code=404,
                                detail="unknown pack: %s" % pack_key)
    return build_workforce(db, tenant_id, limit)


class DispatchRequest(BaseModel):
    department: str
    instruction: str = ""
    lead: Optional[Dict[str, Any]] = None


@router.post("/workforce/dispatch")
def dispatch(req: DispatchRequest,
             tenant_id: int = Depends(demo_read_tenant_id),
             db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Enqueue a real workflow run for one department via the orchestrator."""
    tenant = db.get(Tenant, tenant_id)
    workflows = (RE_WORKFLOWS if tenant is not None
                 and tenant.pack_key == "real_estate" else DEPARTMENT_WORKFLOWS)
    if req.department not in workflows:
        raise HTTPException(
            status_code=400,
            detail="department must be one of: %s"
            % ", ".join(sorted(workflows)))
    workflow_key, _steps = workflows[req.department]
    run = enqueue(db, tenant_id, workflow_key,
                  dispatch_payload(req.department, req.instruction, req.lead))
    return {"run_id": run.id, "status": run.status,
            "department": req.department, "workflow_key": workflow_key}
