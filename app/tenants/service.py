"""Tenant onboarding: slug, tenant row, pack departments/agents seed."""
from __future__ import annotations

import re
from typing import Any, Dict

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Agent, Membership, Tenant, User
from ..packs import PackError, list_packs, load_pack
from ..voice.profiles import resolve_voice_profile


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug[:60].strip("-")


def create_tenant(db: Session, user: User, name: str, pack_key: str) -> Dict[str, Any]:
    if pack_key not in list_packs():
        raise HTTPException(status_code=404, detail="unknown pack")
    try:
        pack = load_pack(pack_key)
    except PackError:
        raise HTTPException(status_code=404, detail="unknown pack")
    slug = slugify(name)
    if not slug:
        raise HTTPException(status_code=422, detail="name must produce a slug")
    if db.scalar(select(Tenant).where(Tenant.slug == slug)) is not None:
        raise HTTPException(status_code=409, detail="tenant slug already exists")
    tenant = Tenant(slug=slug, name=name.strip(), pack_key=pack["key"])
    db.add(tenant)
    db.flush()
    db.add(Membership(tenant_id=tenant.id, user_id=user.id, role="owner"))
    agents = 0
    for dept in pack["departments"]:
        for spec in dept["agents"]:
            gender, voice = resolve_voice_profile(
                spec["name"], spec.get("gender", ""), spec.get("voice", ""))
            db.add(Agent(tenant_id=tenant.id, name=spec["name"],
                         department=dept["key"], role=spec.get("role", ""),
                         skills=", ".join(spec.get("skills", [])),
                         gender=gender, voice=voice))
            agents += 1
    db.commit()
    return {"tenant_id": tenant.id, "slug": slug, "name": tenant.name,
            "pack_key": pack["key"], "departments": len(pack["departments"]),
            "agents": agents}


def _load_pack_or_404(pack_key: str) -> Dict[str, Any]:
    if pack_key not in list_packs():
        raise HTTPException(status_code=404, detail="unknown pack")
    try:
        return load_pack(pack_key)
    except PackError:
        raise HTTPException(status_code=404, detail="unknown pack")


def seed_pack_agents(db: Session, tenant: Tenant, pack: Dict[str, Any]) -> int:
    """Seed pack agents; existing (department, name) rows are kept, never duplicated/deleted."""
    existing = {(a.department, a.name) for a in db.scalars(
        select(Agent).where(Agent.tenant_id == tenant.id))}
    added = 0
    for dept in pack["departments"]:
        for spec in dept["agents"]:
            if (dept["key"], spec["name"]) in existing:
                continue
            gender, voice = resolve_voice_profile(
                spec["name"], spec.get("gender", ""), spec.get("voice", ""))
            db.add(Agent(tenant_id=tenant.id, name=spec["name"],
                         department=dept["key"], role=spec.get("role", ""),
                         skills=", ".join(spec.get("skills", [])),
                         gender=gender, voice=voice))
            added += 1
    return added


def tenant_me(db: Session, tenant_id: int) -> Dict[str, Any]:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    agents = list(db.scalars(select(Agent).where(Agent.tenant_id == tenant.id)
                             .order_by(Agent.department, Agent.name)))
    departments: Dict[str, Any] = {}
    for agent in agents:
        dept = departments.setdefault(agent.department,
                                      {"key": agent.department, "agents": []})
        gender, voice = resolve_voice_profile(agent.name, agent.gender, agent.voice)
        dept["agents"].append({"id": agent.id, "name": agent.name,
                               "role": agent.role, "skills": agent.skills,
                               "status": agent.status, "gender": gender,
                               "voice": voice})
    return {"tenant_id": tenant.id, "name": tenant.name, "slug": tenant.slug,
            "pack_key": tenant.pack_key or "",
            "departments": list(departments.values()),
            "agents": [dict({"id": a.id, "name": a.name, "department": a.department,
                             "role": a.role, "skills": a.skills, "status": a.status},
                            **dict(zip(("gender", "voice"), resolve_voice_profile(a.name, a.gender, a.voice))))
                       for a in agents]}


def switch_pack(db: Session, tenant_id: int, pack_key: str) -> Dict[str, Any]:
    pack = _load_pack_or_404(pack_key)
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    added = seed_pack_agents(db, tenant, pack)
    tenant.pack_key = pack["key"]
    db.commit()
    result = tenant_me(db, tenant.id)
    result["agents_added"] = added
    return result
