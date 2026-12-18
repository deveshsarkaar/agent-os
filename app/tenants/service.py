"""Tenant onboarding: slug, tenant row, pack departments/agents seed."""
from __future__ import annotations

import re
from typing import Any, Dict

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Agent, Membership, Tenant, User
from ..packs import PackError, list_packs, load_pack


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
    tenant = Tenant(slug=slug, name=name.strip())
    db.add(tenant)
    db.flush()
    db.add(Membership(tenant_id=tenant.id, user_id=user.id, role="owner"))
    agents = 0
    for dept in pack["departments"]:
        for spec in dept["agents"]:
            db.add(Agent(tenant_id=tenant.id, name=spec["name"],
                         department=dept["key"], role=spec.get("role", ""),
                         skills=", ".join(spec.get("skills", []))))
            agents += 1
    db.commit()
    return {"tenant_id": tenant.id, "slug": slug, "name": tenant.name,
            "pack_key": pack["key"], "departments": len(pack["departments"]),
            "agents": agents}
