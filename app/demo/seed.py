"""Seed sample data into the demo tenant, per industry pack.

For every pack the demo tenant gets the pack's first 2 agents, 3 clearly
labelled demo leads, 1 pending approval and 1 workflow run, so the demo office never looks
empty whichever industry is picked. Seeding is idempotent: agents are keyed
by (department, name, role), leads by their ``demo-seed:<pack>`` source and
phone, and the approval by its workflow run's idempotency key, so running
this again adds nothing. Nothing here touches a real tenant: it only runs
in demo mode and only writes to the explicit demo tenant.
"""
from __future__ import annotations

import json
from typing import Any, Dict, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agency.catalog import default_specialist
from ..config import settings
from ..leads import Lead
from ..models import Agent, Approval, TaskRun, Tenant, WorkflowRun
from ..packs import default_pack, list_packs, load_pack

AGENTS_PER_PACK = 2
LEADS_PER_PACK = 3


def _demo_tenant(db: Session) -> Tenant:
    tenant = db.scalar(select(Tenant).where(Tenant.slug == settings.demo_tenant_slug))
    if tenant is None:
        tenant = Tenant(slug=settings.demo_tenant_slug, name="Demo Company",
                        pack_key=default_pack())
        db.add(tenant)
        db.flush()
    return tenant


def _seed_agents(db: Session, tenant: Tenant, pack: Dict[str, Any]) -> int:
    specs = [(dept["key"], spec) for dept in pack["departments"]
             for spec in dept["agents"]][:AGENTS_PER_PACK]
    rows = list(db.scalars(select(Agent).where(Agent.tenant_id == tenant.id)))
    existing = {(a.department, a.name, a.role) for a in rows}
    for agent in rows:
        if not agent.specialist:
            agent.specialist = default_specialist(agent.department)
    added = 0
    for department, spec in specs:
        if (department, spec["name"], spec.get("role", "")) in existing:
            continue
        db.add(Agent(tenant_id=tenant.id, name=spec["name"], department=department,
                     role=spec.get("role", ""),
                     skills=", ".join(spec.get("skills", [])),
                     specialist=default_specialist(department)))
        added += 1
    return added


def _seed_leads(db: Session, tenant: Tenant, pack: Dict[str, Any], pack_index: int) -> int:
    source = "demo-seed:%s" % pack["key"]
    existing = {lead.phone for lead in db.scalars(select(Lead).where(
        Lead.tenant_id == tenant.id, Lead.source == source))}
    added = 0
    for number in range(1, LEADS_PER_PACK + 1):
        phone = "98100%03d%02d" % (pack_index, number)
        if phone in existing:
            continue
        db.add(Lead(tenant_id=tenant.id, name="Demo Lead %d" % number, phone=phone,
                    source=source,
                    message="Demo enquiry for %s. Sample data, not a real customer."
                            % pack["name"]))
        added += 1
    return added


def _seed_approval(db: Session, tenant: Tenant, pack: Dict[str, Any]) -> Dict[str, int]:
    key = "demo-seed:%s:approval" % pack["key"]
    run = db.scalar(select(WorkflowRun).where(
        WorkflowRun.tenant_id == tenant.id, WorkflowRun.idempotency_key == key))
    if run is not None:
        return {"approvals": 0, "runs": 0}  # already seeded
    workflows = pack.get("workflows") or [{}]
    run = WorkflowRun(
        tenant_id=tenant.id, workflow_key=workflows[0].get("key", "demo_seed"),
        idempotency_key=key, status="running",
        payload=json.dumps({"pack": pack["key"], "demo": True,
                            "lead": {"name": "Demo Lead 1",
                                     "message": "Demo enquiry for %s." % pack["name"]}},
                           ensure_ascii=False))
    db.add(run)
    db.flush()
    # Parked in waiting_approval so the worker never claims or sends anything;
    # it only becomes real work if a human approves it in the dashboard.
    task = TaskRun(run_id=run.id, tenant_id=tenant.id, step="send",
                   idempotency_key="%s:send" % key, status="waiting_approval")
    db.add(task)
    db.flush()
    return {"approvals": _add_approval(db, tenant, pack, run, task), "runs": 1}


def _add_approval(db: Session, tenant: Tenant, pack: Dict[str, Any],
                  run: WorkflowRun, task: Optional[TaskRun] = None) -> int:
    if task is None:
        task = db.scalar(select(TaskRun).where(
            TaskRun.run_id == run.id, TaskRun.step == "send"))
    db.add(Approval(
        tenant_id=tenant.id, run_id=run.id, task_id=task.id if task else None,
        reason="Demo approval (%s): approve the sample outreach message before send"
               % pack["name"]))
    return 1


def seed_demo_pack(db: Session, tenant: Tenant, pack_key: str,
                   pack_index: int = 0) -> Dict[str, int]:
    """Seed one pack: 2 agents / 3 leads / 1 approval / 1 run. Caller commits."""
    pack = load_pack(pack_key)
    seeded = {"agents": _seed_agents(db, tenant, pack),
              "leads": _seed_leads(db, tenant, pack, pack_index)}
    seeded.update(_seed_approval(db, tenant, pack))
    return seeded


def seed_demo(db: Session,
              pack_keys: Optional[Iterable[str]] = None) -> Dict[str, Dict[str, int]]:
    """Seed the demo tenant for every pack (or ``pack_keys``). No-op outside demo mode."""
    if not settings.demo_mode:
        return {}
    tenant = _demo_tenant(db)
    keys = list(pack_keys) if pack_keys is not None else list_packs()
    summary = {key: seed_demo_pack(db, tenant, key, index)
               for index, key in enumerate(keys)}
    db.commit()
    return summary
