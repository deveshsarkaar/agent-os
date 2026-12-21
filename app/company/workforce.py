"""Live workforce: department-matched agent assignment + DB-backed roster.

Every value returned here is counted/read from Agent, Lead, WorkflowRun
and Approval rows for the one tenant. Nothing is fabricated: an empty
tenant reports zeros and empty lists.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..demo.real_estate import company_profile
from ..leads import Lead
from ..models import Agent, Approval, Tenant, UsageRecord, WorkflowRun
from ..voice.profiles import resolve_voice_profile
from ..workflows.it_workforce import DEPARTMENT_WORKFLOWS, STEP_DEPARTMENTS
from ..workflows.real_estate_workforce import (
    DEPARTMENT_WORKFLOWS as RE_WORKFLOWS, STEP_DEPARTMENTS as RE_STEP_DEPARTMENTS,
)
from .structure import department_catalog

WORKING_STATUSES = ("working", "busy", "running")
IDLE_TASK = "Waiting for work"


def department_for_step(step: str, pack_key: str = "") -> Optional[str]:
    if pack_key == "real_estate":
        return RE_STEP_DEPARTMENTS.get(step) or STEP_DEPARTMENTS.get(step)
    return STEP_DEPARTMENTS.get(step)


def pick_agent(db: Session, tenant_id: int, step: str) -> Optional[Agent]:
    """Idle agent from the step's department first, then any in it."""
    tenant = db.get(Tenant, tenant_id)
    department = department_for_step(step, tenant.pack_key if tenant else "")
    if department:
        agent = db.scalar(select(Agent).where(
            Agent.tenant_id == tenant_id, Agent.department == department,
            Agent.status == "idle").order_by(Agent.id).limit(1))
        if agent is not None:
            return agent
        agent = db.scalar(select(Agent).where(
            Agent.tenant_id == tenant_id, Agent.department == department)
            .order_by(Agent.id).limit(1))
        if agent is not None:
            return agent
    return db.scalar(select(Agent).where(
        Agent.tenant_id == tenant_id).order_by(Agent.id).limit(1))


def _task_label(step: str, payload: Dict[str, Any]) -> str:
    lead = payload.get("lead") or {}
    subject = (lead.get("name") or lead.get("company")
               or payload.get("instruction") or "")
    label = step.replace("_", " ").title()
    return ("%s: %s" % (label, subject)).strip()[:300] if subject else label


def mark_working(db: Session, agent: Agent, step: str,
                 payload: Dict[str, Any]) -> None:
    """Persist working status before execution so the dashboard sees it."""
    agent.status = "working"
    agent.current_task = _task_label(step, payload)
    db.commit()


def mark_idle(agent: Agent) -> None:
    """Reset in-session; the caller's complete/fail/approval commits it."""
    agent.status = "idle"
    agent.current_task = IDLE_TASK


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _activity(db: Session, tenant_id: int, limit: int = 30) -> List[Dict[str, Any]]:
    now = datetime.now(timezone.utc)
    rows: List[Dict[str, Any]] = []

    def add(kind: str, title: str, department: str,
            created: Optional[datetime]) -> None:
        created = _aware(created)
        rows.append({
            "kind": kind, "title": title, "department": department,
            "ago_minutes": int((now - created).total_seconds() // 60)
            if created else None,
            "created_at": created.isoformat() if created else None})

    for lead in db.scalars(select(Lead).where(Lead.tenant_id == tenant_id)
                           .order_by(Lead.created_at.desc())
                           .limit(limit)).all():
        add("lead", "New lead: %s" % lead.name, "lead_research",
            lead.created_at)
    workflow_department = {}
    for mapping in (DEPARTMENT_WORKFLOWS, RE_WORKFLOWS):
        for dept, (key, _steps) in mapping.items():
            workflow_department[key] = dept
    for run in db.scalars(select(WorkflowRun).where(
            WorkflowRun.tenant_id == tenant_id)
            .order_by(WorkflowRun.created_at.desc()).limit(limit)).all():
        department = workflow_department.get(run.workflow_key)
        if department is None:
            department = ("outreach" if "outreach" in run.workflow_key
                          else "sales")
        add(run.workflow_key,
            "%s run %s" % (run.workflow_key.replace("_", " ").title(),
                           run.status),
            department, run.created_at)
    for approval in db.scalars(select(Approval).where(
            Approval.tenant_id == tenant_id)
            .order_by(Approval.created_at.desc()).limit(limit)).all():
        add("approval", approval.reason or "Approval %s" % approval.status,
            "sales", approval.created_at)
    rows.sort(key=lambda row: row["created_at"] or "", reverse=True)
    return rows[:limit]


def build_workforce(db: Session, tenant_id: int,
                    limit: int = 200) -> Dict[str, Any]:
    tenant = db.get(Tenant, tenant_id)
    agents = db.scalars(select(Agent).where(
        Agent.tenant_id == tenant_id).order_by(Agent.id)).all()
    last_active = dict(db.execute(
        select(UsageRecord.agent_id, func.max(UsageRecord.created_at))
        .where(UsageRecord.tenant_id == tenant_id,
               UsageRecord.agent_id.is_not(None))
        .group_by(UsageRecord.agent_id)).all())

    departments: List[Dict[str, Any]] = []
    for key, name, _expected in department_catalog(tenant, agents):
        rows = [a for a in agents if a.department == key]
        departments.append({
            "key": key, "name": name, "count": len(rows),
            "working": sum(1 for a in rows if a.status in WORKING_STATUSES),
            "idle": sum(1 for a in rows if a.status == "idle"),
            "online": sum(1 for a in rows if a.status != "offline"),
        })

    order = {key: i for i, (key, _n, _c) in enumerate(DEPARTMENTS)}
    employees = []
    for agent in sorted(agents, key=lambda a: (order.get(a.department, 99),
                                               a.id))[:limit]:
        active = _aware(last_active.get(agent.id))
        gender, voice = resolve_voice_profile(
            agent.name, agent.gender, agent.voice)
        employees.append({
            "id": "ag_%d" % agent.id, "name": agent.name, "role": agent.role,
            "department": agent.department, "status": agent.status,
            "current_task": agent.current_task,
            "gender": gender, "voice": voice,
            "last_active": active.isoformat() if active else None,
        })

    return {
        "company": company_profile(tenant),
        "summary": {
            "total": len(agents),
            "working": sum(1 for a in agents if a.status in WORKING_STATUSES),
            "idle": sum(1 for a in agents if a.status == "idle"),
            "online": sum(1 for a in agents if a.status != "offline"),
        },
        "departments": departments,
        "employees": employees,
        "recent_activity": _activity(db, tenant_id),
    }


def dispatch_payload(department: str, instruction: str,
                     lead: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    return {"department": department, "instruction": instruction or "",
            "lead": lead or {}}


def parse_payload(raw: str) -> Dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}
