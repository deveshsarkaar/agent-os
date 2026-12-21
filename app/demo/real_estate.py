"""Ghar Leads (Real Estate) demo company and idempotent pack roster.

The live demo tenant is the real-estate workspace: its profile is Ghar Leads
and its roster is exactly the real-estate pack's configured agents. Other
demo agents are removed from this demo tenant only. Every boot ends in the
same state; no real customer tenant is touched.
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    Agent, AgentPermission, Approval, MeetingTurn, TaskRun, Tenant, UsageRecord,
    WorkflowRun,
)
from ..leads import Lead
from ..packs import load_pack
from ..voice.profiles import resolve_voice_profile

PACK_KEY = "real_estate"

PROFILE: Dict[str, Any] = {
    "name": "Ghar Leads",
    "brand_name": "Ghar Leads",
    "tagline": "Har property, sahi grahak tak",
    "owner_name": "Devesh",
    "initials": "GL",
    "pack_key": PACK_KEY,
    "industry_label": "Real Estate",
    "location": "Dewas, Madhya Pradesh, India",
    "logo_url": "",
}


def company_profile(tenant: Optional[Tenant]) -> Dict[str, Any]:
    """Company block for the demo tenant; generic tenants keep their own name."""
    if tenant is None or tenant.slug == settings.demo_tenant_slug:
        return dict(PROFILE)
    return {
        "name": tenant.name,
        "brand_name": tenant.name,
        "tagline": "",
        "owner_name": "",
        "initials": "".join(part[0] for part in tenant.name.split()[:2]).upper(),
        "pack_key": tenant.pack_key or "",
        "industry_label": "",
        "location": "",
        "logo_url": "",
    }


def roster() -> list[Tuple[str, Dict[str, Any]]]:
    pack = load_pack(PACK_KEY)
    return [(dept["key"], spec) for dept in pack["departments"]
            for spec in dept["agents"]]


def ensure_real_estate_demo(db: Session) -> Dict[str, int]:
    """Make the demo tenant Ghar Leads with exactly the real-estate roster."""
    if not settings.demo_mode:
        return {"agents": 0, "removed": 0}
    tenant = db.scalar(select(Tenant).where(
        Tenant.slug == settings.demo_tenant_slug))
    if tenant is None:
        tenant = Tenant(slug=settings.demo_tenant_slug,
                        name=PROFILE["name"], pack_key=PACK_KEY)
        db.add(tenant)
        db.flush()
    tenant.name = PROFILE["name"]
    tenant.pack_key = PACK_KEY

    wanted = {(dept, spec["name"], spec.get("role", "")): spec
              for dept, spec in roster()}
    existing = db.scalars(select(Agent).where(
        Agent.tenant_id == tenant.id)).all()
    kept = set()
    removed = 0
    for agent in existing:
        key = (agent.department, agent.name, agent.role)
        if key in wanted and key not in kept:
            kept.add(key)
            spec = wanted[key]
            agent.skills = ", ".join(spec.get("skills", []))
            gender, voice = resolve_voice_profile(
                agent.name, spec.get("gender", ""), spec.get("voice", ""))
            agent.gender = gender
            agent.voice = voice
            continue
        db.execute(update(MeetingTurn).where(
            MeetingTurn.agent_id == agent.id).values(agent_id=None))
        db.execute(update(UsageRecord).where(
            UsageRecord.agent_id == agent.id).values(agent_id=None))
        for perm in db.scalars(select(AgentPermission).where(
                AgentPermission.agent_id == agent.id)):
            db.delete(perm)
        db.delete(agent)
        removed += 1
    added = 0
    for (dept, name, role), spec in wanted.items():
        if (dept, name, role) in kept:
            continue
        gender, voice = resolve_voice_profile(
            name, spec.get("gender", ""), spec.get("voice", ""))
        db.add(Agent(tenant_id=tenant.id, name=name, department=dept,
                     role=role, skills=", ".join(spec.get("skills", [])),
                     gender=gender, voice=voice))
        added += 1
    stale_runs = db.scalars(select(WorkflowRun).where(
        WorkflowRun.tenant_id == tenant.id,
        WorkflowRun.idempotency_key.like("demo-seed:%"),
        ~WorkflowRun.idempotency_key.like("demo-seed:real_estate%"))).all()
    removed_runs = 0
    for run in stale_runs:
        for task in db.scalars(select(TaskRun).where(
                TaskRun.run_id == run.id)).all():
            db.delete(task)
        for approval in db.scalars(select(Approval).where(
                Approval.run_id == run.id)).all():
            db.delete(approval)
        db.delete(run)
        removed_runs += 1
    stale_leads = db.scalars(select(Lead).where(
        Lead.tenant_id == tenant.id,
        Lead.source.like("demo-seed:%"),
        ~Lead.source.like("demo-seed:real_estate%"))).all()
    for lead in stale_leads:
        db.delete(lead)
    db.commit()
    return {"agents": added, "removed": removed,
            "removed_leads": len(stale_leads), "removed_runs": removed_runs}
