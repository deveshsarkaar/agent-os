"""Propvance IT company profile + idempotent 75-agent demo roster.

The demo tenant is the IT company dashboard tenant: when its pack is
``it_services`` the profile below is what /api/bootstrap and
/api/company/overview report, and the roster is exactly the pack's
75 agents (20/18/12/15/10). Old demo agents seeded for other packs are
removed from the demo tenant only, so the dashboard never shows the
real-estate roster. Running this at every boot is idempotent: the end
state is always the same 75 rows.
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Agent, AgentPermission, MeetingTurn, Tenant, UsageRecord
from ..packs import load_pack

PACK_KEY = "it_services"
DEPARTMENTS = (
    ("lead_research", "Lead Research", 20),
    ("outreach", "Outreach", 18),
    ("calling", "Calling", 12),
    ("sales", "Sales", 15),
    ("content", "Content Creation", 10),
)

PROFILE: Dict[str, Any] = {
    "name": "Propvance IT Solutions Pvt. Ltd.",
    "brand_name": "Propvance",
    "tagline": "Your Growth Partner in the Digital Era",
    "owner_name": "Devesh",
    "initials": "DJ",
    "pack_key": PACK_KEY,
    "industry_label": "IT Solutions",
    "location": "Dewas, Madhya Pradesh, India",
    "logo_url": "/assets/propvance-logo.jpg",
}


def company_profile(tenant: Optional[Tenant]) -> Dict[str, Any]:
    """Company block for a tenant; Propvance profile only for the demo tenant."""
    if tenant is not None and tenant.slug == settings.demo_tenant_slug:
        return dict(PROFILE)
    if tenant is None:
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


def ensure_it_company_demo(db: Session) -> Dict[str, int]:
    """Make the demo tenant the Propvance IT company with exactly 75 agents.

    No-op outside demo mode. Caller commits (this commits itself so it can
    run last in the lifespan, after the generic demo seed).
    """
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
            agent.skills = ", ".join(wanted[key].get("skills", []))
            continue
        # Old demo roster (other packs / duplicates): remove safely.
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
        db.add(Agent(tenant_id=tenant.id, name=name, department=dept,
                     role=role,
                     skills=", ".join(spec.get("skills", []))))
        added += 1
    db.commit()
    return {"agents": added, "removed": removed}
