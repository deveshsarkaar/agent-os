"""Tenant onboarding: slug, tenant row, pack departments/agents seed."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Optional

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..company.structure import extra_departments
from ..config import settings
from ..models import Agent, AuditEvent, Membership, Tenant, User
from ..packs import PackError, default_pack, list_packs, load_pack
from ..packs.roster_sync import sync_real_estate_roster
from ..voice.profiles import resolve_voice_profile


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug[:60].strip("-")


# Industry slugs (taxonomy, hyphenated) that do not hyphen-normalise onto a
# pack key; mirrors app.demo.industries.SLUG_ALIASES.
_INDUSTRY_ALIASES = {"automotive_dealership": "car_dealer"}


def _normalize_pack_slug(raw: Optional[str]) -> Optional[str]:
    text = (raw or "").strip().lower().replace("-", "_")
    if not text:
        return None
    return _INDUSTRY_ALIASES.get(text, text)


def _load_pack_or_404(pack_key: str) -> Dict[str, Any]:
    """Pack by key or hyphenated industry slug (``real-estate``)."""
    key = _normalize_pack_slug(pack_key) or ""
    if key not in list_packs():
        raise HTTPException(status_code=404, detail="unknown pack")
    try:
        return load_pack(key)
    except PackError:
        raise HTTPException(status_code=404, detail="unknown pack")


def _seed_departments(pack: Dict[str, Any]) -> Any:
    """The one onboarding roster: pack departments plus activation extras.

    Real estate also gets Social Media, Ads and SEO/AEO/GEO/VEO (see
    app.company.structure). Create, activate and pack-switch all seed
    this same list, so a new tenant's departments/agents never depend
    on which onboarding path created it.
    """
    return list(pack["departments"]) + [
        dept for dept in extra_departments(pack["key"])
        if dept["key"] not in {d["key"] for d in pack["departments"]}]


def _is_demo_slug(slug: str) -> bool:
    demo = settings.demo_tenant_slug
    return slug == demo or slug.startswith(demo + "-")


def _kpis(db: Session, tenant: Tenant, pack: Dict[str, Any]) -> Dict[str, Any]:
    """Honest tenant-scoped KPIs: recorded counts, else None (never demo)."""
    from ..demo.industries import kpis_for
    from ..reports.pack_kpis import business_strip, with_kpi_aliases

    return with_kpi_aliases(kpis_for(db, tenant, pack),
                            business_strip(db, tenant.id))


def create_tenant(db: Session, user: User, name: str, pack_key: str) -> Dict[str, Any]:
    pack = _load_pack_or_404(pack_key)
    slug = slugify(name)
    if not slug:
        raise HTTPException(status_code=422, detail="name must produce a slug")
    if _is_demo_slug(slug):
        # The demo slug (and per-pack demo-<pack> slugs) belong to the
        # seeded demo tenant: a real tenant claiming one would be
        # renamed/re-rostered by the demo ensure at boot, and demo
        # reads would serve its rows as sample data.
        raise HTTPException(status_code=409,
                            detail="tenant slug is reserved for the demo tenant")
    if db.scalar(select(Tenant).where(Tenant.slug == slug)) is not None:
        raise HTTPException(status_code=409, detail="tenant slug already exists")
    tenant = Tenant(slug=slug, name=name.strip(), pack_key=pack["key"])
    db.add(tenant)
    db.flush()
    db.add(Membership(tenant_id=tenant.id, user_id=user.id, role="owner"))
    departments = _seed_departments(pack)
    agents = seed_pack_agents(db, tenant, dict(pack, departments=departments))
    db.commit()
    return {"tenant_id": tenant.id, "slug": slug, "name": tenant.name,
            "pack_key": pack["key"], "departments": len(departments),
            "department_keys": [dept["key"] for dept in departments],
            "agents": agents, "kpis": _kpis(db, tenant, pack)}


def seed_pack_agents(db: Session, tenant: Tenant, pack: Dict[str, Any]) -> int:
    """Seed pack agents; existing (department, name) rows are kept, never duplicated/deleted."""
    # M-PROD-14: already-activated real_estate tenants get the common
    # names in place (ids preserved) before the existence check.
    sync_real_estate_roster(db, tenant.id, pack)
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
    # Blank state is honest: a tenant with no seeded agents yet still
    # shows its own pack's departments with empty agent lists (extras
    # only once actually seeded), never another tenant's roster.
    pack = None
    pack_key = _normalize_pack_slug(tenant.pack_key)
    if pack_key is not None and pack_key in list_packs():
        try:
            pack = load_pack(pack_key)
        except PackError:
            pack = None
    departments: Dict[str, Any] = {}
    if pack is not None:
        present = {agent.department for agent in agents}
        for dept in pack["departments"]:
            departments[dept["key"]] = {"key": dept["key"],
                                        "name": dept["name"], "agents": []}
        for dept in extra_departments(pack["key"]):
            if dept["key"] in present and dept["key"] not in departments:
                departments[dept["key"]] = {"key": dept["key"],
                                            "name": dept["name"], "agents": []}
    for agent in agents:
        dept = departments.setdefault(
            agent.department,
            {"key": agent.department,
             "name": agent.department.replace("_", " ").title(), "agents": []})
        gender, voice = resolve_voice_profile(agent.name, agent.gender, agent.voice)
        dept["agents"].append({"id": agent.id, "name": agent.name,
                               "role": agent.role, "skills": agent.skills,
                               "status": agent.status, "gender": gender,
                               "voice": voice})
    return {"tenant_id": tenant.id, "name": tenant.name, "slug": tenant.slug,
            "pack_key": pack["key"] if pack is not None else (tenant.pack_key or ""),
            "departments": list(departments.values()),
            "kpis": _kpis(db, tenant, pack) if pack is not None else {},
            "agents": [dict({"id": a.id, "name": a.name, "department": a.department,
                             "role": a.role, "skills": a.skills, "status": a.status},
                            **dict(zip(("gender", "voice"), resolve_voice_profile(a.name, a.gender, a.voice))))
                       for a in agents]}


def _resolve_activation_pack(pack_key: Optional[str],
                             industry: Optional[str],
                             tenant: Tenant) -> Dict[str, Any]:
    """Chosen pack for activation. Only organization_name is compulsory, so
    the pack is optional and defaults sensibly, in this order:

    1. explicit ``pack_key`` (wins over industry), 2. ``industry`` slug,
    3. the tenant's existing pack (register stores the hyphenated industry
    slug there), 4. ``default_pack()`` (real_estate unless DEFAULT_PACK
    says otherwise). The wizard's ``other`` industry has no pack of its
    own, so it falls through to 3/4 with the custom name recorded.
    An explicitly named pack/industry that is unknown or not enabled for
    onboarding is 404, like create/switch. Hyphenated slugs
    (``real-estate``) are accepted everywhere.
    """
    chosen = _normalize_pack_slug(pack_key)
    if chosen is not None:
        return _load_pack_or_404(chosen)
    slug = _normalize_pack_slug(industry)
    if slug is not None and slug != "other":
        return _load_pack_or_404(slug)
    existing = _normalize_pack_slug(tenant.pack_key)
    if existing is not None and existing in list_packs():
        return _load_pack_or_404(existing)
    return _load_pack_or_404(_normalize_pack_slug(default_pack()) or "")


def _is_demo_tenant(tenant: Tenant) -> bool:
    slug = settings.demo_tenant_slug
    return tenant.slug == slug or tenant.slug.startswith(slug + "-")


def activate_onboarding(db: Session, tenant_id: int,
                        payload: Dict[str, Any]) -> Dict[str, Any]:
    """Activate the caller's own tenant onboarding for the chosen pack.

    Tenant scope comes from the authenticated membership resolution in the
    route, never from the payload: a payload tenant_id naming another
    tenant is denied (403). Seeding reuses seed_pack_agents, so
    re-activation adds no duplicates and never deletes another pack's
    rows. Activation state persists in existing fields only:
    Tenant.pack_key + Tenant.name, the seeded Agent rows, and an
    AuditEvent carrying the wizard answers that have no column of their
    own (brand/category/activities/tools/team size; the WhatsApp number
    itself is not stored, only whether one was given). The shared demo
    tenant cannot be activated (403) -- writes never fake-activate demo.
    """
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    wanted = payload.get("tenant_id")
    if wanted is not None and int(wanted) != tenant.id:
        raise HTTPException(status_code=403,
                            detail="cannot activate another tenant")
    if _is_demo_tenant(tenant):
        raise HTTPException(
            status_code=403,
            detail="demo tenant cannot be activated; register a real tenant")
    pack = _resolve_activation_pack(payload.get("pack_key"),
                                    payload.get("industry"), tenant)
    organization_name = (payload.get("organization_name") or "").strip()
    if not organization_name:
        raise HTTPException(status_code=422,
                            detail="organization_name is required")
    # Register already stores pack_key=industry, so pack_key alone does
    # not mean the office was ever activated (FE-PROD-16): only count it
    # active when agents were seeded before this call, or a prior
    # onboarding audit event for this pack exists. A fresh register
    # (0 agents, same pack_key) therefore reports "activated" on the
    # first call and "already_active" only on a repeat.
    agents_before = int(db.scalar(
        select(func.count()).select_from(Agent)
        .where(Agent.tenant_id == tenant.id)) or 0)
    prior_audit = db.scalar(select(AuditEvent.id).where(
        AuditEvent.tenant_id == tenant.id,
        AuditEvent.action.in_(("onboarding.activated",
                               "onboarding.reactivated")),
        AuditEvent.target == pack["key"]).limit(1)) is not None
    was_active = (_normalize_pack_slug(tenant.pack_key) == pack["key"]
                  and (agents_before > 0 or prior_audit))
    seed_departments = _seed_departments(pack)
    added = seed_pack_agents(
        db, tenant, dict(pack, departments=seed_departments))
    tenant.pack_key = pack["key"]
    tenant.name = organization_name
    onboarding = {
        "organization_name": organization_name,
        "brand_name": payload.get("brand_name") or None,
        "category": payload.get("category") or None,
        "custom_industry_name": payload.get("custom_industry_name") or None,
        "activities": list(payload.get("activities") or []),
        "tools": list(payload.get("tools") or []),
        "team_size": payload.get("team_size"),
        "broker_count": payload.get("broker_count"),
        "whatsapp_number_present": bool(payload.get("whatsapp_number")),
    }
    db.add(AuditEvent(
        tenant_id=tenant.id, actor="onboarding",
        action="onboarding.reactivated" if was_active else "onboarding.activated",
        target=pack["key"],
        meta=json.dumps({"pack_key": pack["key"],
                         "industry": payload.get("industry") or None,
                         "agents_added": added, **onboarding},
                        ensure_ascii=False)))
    db.commit()

    # Counts/names read back from DB rows, never from the pack config alone:
    # only roster agents actually present for this tenant are counted.
    rows = list(db.scalars(select(Agent).where(Agent.tenant_id == tenant.id)))
    present = {(a.department, a.name) for a in rows}
    departments = []
    agents_seeded = 0
    for dept in seed_departments:
        names = [spec["name"] for spec in dept["agents"]
                 if (dept["key"], spec["name"]) in present]
        agents_seeded += len(names)
        departments.append({"key": dept["key"], "name": dept["name"],
                            "agents": len(names), "agent_names": names})
    agents_total = int(db.scalar(
        select(func.count()).select_from(Agent)
        .where(Agent.tenant_id == tenant.id)) or 0)
    return {
        "ok": True,
        "status": "already_active" if was_active else "activated",
        "tenant": {"tenant_id": tenant.id, "slug": tenant.slug,
                   "name": tenant.name, "pack_key": tenant.pack_key},
        "tenant_id": tenant.id, "slug": tenant.slug, "name": tenant.name,
        "pack_key": tenant.pack_key,
        "pack": {"key": pack["key"], "name": pack["name"],
                 "version": pack["version"]},
        "industry": payload.get("industry") or None,
        "departments": departments,
        "departments_seeded": len(departments),
        "agents_added": added,
        "agents_seeded": agents_seeded,
        "agents_total": agents_total,
        "kpis": _kpis(db, tenant, pack),
        "onboarding": onboarding,
    }


def switch_pack(db: Session, tenant_id: int, pack_key: str) -> Dict[str, Any]:
    pack = _load_pack_or_404(pack_key)
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    added = seed_pack_agents(
        db, tenant, dict(pack, departments=_seed_departments(pack)))
    tenant.pack_key = pack["key"]
    db.commit()
    result = tenant_me(db, tenant.id)
    result["agents_added"] = added
    return result
