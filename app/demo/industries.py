"""Pack-aware industry demo payloads (M-PROD-02).

One demo tenant per industry pack, seeded idempotently from the pack
config in ``app/packs/<key>.json`` (full roster, never a deletion), so
``?pack=clinic`` shows the clinic office while the default request keeps
serving the Ghar Leads real-estate demo exactly as before.

Pack selection precedence (documented contract): the ``?pack=`` query
parameter wins over the ``X-Pack`` header; with neither, callers keep
their legacy default. Hyphenated industry slugs from /api/industries
(``marketing-agency``) are accepted as aliases of pack keys
(``marketing_agency``).

KPI values are counted from tenant-scoped DB rows or ``None`` when the
metric has no recorded source yet -- never invented numbers.
"""
from __future__ import annotations

import json
import re
from contextlib import contextmanager
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..leads import Lead
from ..models import Agent, Approval, EventOutbox, Tenant, WorkflowRun, utcnow
from ..packs import PackError, list_packs, load_pack
from ..packs.roster_sync import sync_real_estate_roster
from ..voice.profiles import resolve_voice_profile
from .seed import seed_demo_pack

DEFAULT_PACK = "real_estate"
# Industry slugs (taxonomy) that do not hyphen-normalise onto a pack key.
SLUG_ALIASES = {"automotive_dealership": "car_dealer"}
# Mirrors the dashboard palette in app.main.department_cards.
PALETTE = ["#cdbcff", "#b9e2ff", "#ffd1e8", "#c8f0d9",
           "#ffe7b9", "#dcf3b9", "#c1eaff", "#ffcaca"]
_SLUG_RE = re.compile(r"^[a-z][a-z0-9_]*$")


class UnknownPackError(ValueError):
    """Raised for a pack slug that is not an installed industry pack."""


def normalize_pack_slug(raw: Optional[str]) -> Optional[str]:
    """Normalise a requested slug to a pack key, or None when absent."""
    text = (raw or "").strip().lower().replace("-", "_")
    if not text:
        return None
    return SLUG_ALIASES.get(text, text)


def resolve_requested_pack(query_pack: Optional[str],
                           header_pack: Optional[str]) -> Optional[str]:
    """Query parameter wins over the X-Pack header; neither means default."""
    return normalize_pack_slug(query_pack) or normalize_pack_slug(header_pack)


def load_known_pack(pack_key: str) -> Dict[str, Any]:
    """Load an installed pack config or raise UnknownPackError.

    Demo reads serve every installed pack (the industries chooser lists
    them all); ENABLED_PACKS still gates onboarding, not this demo.
    """
    if not _SLUG_RE.match(pack_key or ""):
        raise UnknownPackError("unknown pack: %s" % pack_key)
    try:
        return load_pack(pack_key)
    except PackError:
        raise UnknownPackError("unknown pack: %s" % pack_key) from None


def known_pack_key(raw: Optional[str]) -> Optional[str]:
    """Pack key for an industry slug, or None when no pack matches."""
    key = normalize_pack_slug(raw)
    if key is None:
        return None
    try:
        load_known_pack(key)
    except UnknownPackError:
        return None
    return key


def demo_tenant_slug(pack_key: str) -> str:
    """Real estate keeps the original demo tenant; other packs get their own."""
    if pack_key == DEFAULT_PACK:
        return settings.demo_tenant_slug
    return ("%s-%s" % (settings.demo_tenant_slug, pack_key))[:64]


def company_profile_for(pack: Dict[str, Any]) -> Dict[str, Any]:
    """Demo company block for a pack, reusing the named brand profiles."""
    if pack["key"] == DEFAULT_PACK:
        from .real_estate import PROFILE
        return dict(PROFILE)
    if pack["key"] == "it_services":
        from .company import PROFILE
        return dict(PROFILE)
    name = "%s Demo" % pack["name"]
    return {
        "name": name,
        "brand_name": name,
        "tagline": "",
        "owner_name": "",
        "initials": "".join(part[0] for part in pack["name"].split()[:2]).upper(),
        "pack_key": pack["key"],
        "industry_label": pack["name"],
        "location": "",
        "logo_url": "",
    }


def _roster(pack: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    return [(dept["key"], spec) for dept in pack["departments"]
            for spec in dept["agents"]]


def ensure_pack_demo(db: Session, pack_key: str) -> Optional[Tenant]:
    """Seed (idempotently, tenant-scoped) and return the pack demo tenant.

    Adds the pack's full agent roster plus the shared demo seed (leads,
    parked approval, run) via ``seed_demo_pack``. Nothing is deleted and
    no other tenant is touched. Outside demo mode nothing is written:
    an already-seeded tenant is returned, otherwise None and callers
    serve the pack config without DB rows.
    """
    pack = load_known_pack(pack_key)
    slug = demo_tenant_slug(pack_key)
    tenant = db.scalar(select(Tenant).where(Tenant.slug == slug))
    if not settings.demo_mode:
        return tenant
    profile = company_profile_for(pack)
    if tenant is None:
        tenant = Tenant(slug=slug, name=profile["name"], pack_key=pack_key)
        db.add(tenant)
        db.flush()
    elif pack_key != DEFAULT_PACK:
        # Our own per-pack demo tenant: keep its identity on the pack.
        # The shared real-estate demo tenant is owned by
        # ensure_real_estate_demo, so it is never renamed here.
        tenant.name = profile["name"]
        tenant.pack_key = pack_key
    # M-PROD-14: rename old-roster rows in place before matching, so an
    # already-seeded demo tenant keeps its ids and gains no duplicates.
    sync_real_estate_roster(db, tenant.id, pack)
    existing = {(a.department, a.name, a.role): a for a in db.scalars(
        select(Agent).where(Agent.tenant_id == tenant.id))}
    for department, spec in _roster(pack):
        key = (department, spec["name"], spec.get("role", ""))
        gender, voice = resolve_voice_profile(
            spec["name"], spec.get("gender", ""), spec.get("voice", ""))
        agent = existing.get(key)
        if agent is None:
            db.add(Agent(tenant_id=tenant.id, name=spec["name"],
                         department=department, role=spec.get("role", ""),
                         skills=", ".join(spec.get("skills", [])),
                         gender=gender, voice=voice))
        else:
            agent.skills = ", ".join(spec.get("skills", []))
            agent.gender = gender
            agent.voice = voice
    db.flush()
    index = list_packs().index(pack_key) if pack_key in list_packs() else 0
    seed_demo_pack(db, tenant, pack_key, index)
    db.commit()
    return tenant


def _agent_payload(agent_id: Any, department: str, spec: Dict[str, Any],
                   status: str = "idle",
                   current_task: str = "Waiting for work") -> Dict[str, Any]:
    gender, voice = resolve_voice_profile(
        spec["name"], spec.get("gender", ""), spec.get("voice", ""))
    return {"id": agent_id, "name": spec["name"], "department": department,
            "role": spec.get("role", ""), "skills": list(spec.get("skills", [])),
            "status": status, "current_task": current_task,
            "gender": gender, "voice": voice,
            "stats": {"done_today": 0, "failed_today": 0},
            "tools": list(spec.get("tools", []))}


def agent_payloads(db: Session, tenant: Optional[Tenant],
                   pack: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Pack roster in pack order, plus any extra agents on the demo tenant."""
    rows: Dict[Tuple[str, str, str], Agent] = {}
    extras: List[Agent] = []
    if tenant is not None:
        wanted = {(dept, spec["name"], spec.get("role", ""))
                  for dept, spec in _roster(pack)}
        for agent in db.scalars(select(Agent).where(
                Agent.tenant_id == tenant.id).order_by(Agent.id)):
            key = (agent.department, agent.name, agent.role)
            if key in wanted and key not in rows:
                rows[key] = agent
            else:
                extras.append(agent)
    payloads = []
    for department, spec in _roster(pack):
        row = rows.get((department, spec["name"], spec.get("role", "")))
        if row is not None:
            payload = _agent_payload("ag_%d" % row.id, department,
                                     {**spec, "gender": row.gender,
                                      "voice": row.voice},
                                     row.status, row.current_task)
            payload["skills"] = [s.strip() for s in row.skills.split(",")
                                 if s.strip()] or payload["skills"]
        else:
            payload = _agent_payload(
                spec.get("id") or "%s:%s:%s" % (pack["key"], department,
                                                spec["name"]),
                department, spec)
        payloads.append(payload)
    for agent in extras:
        payloads.append(_agent_payload(
            "ag_%d" % agent.id, agent.department,
            {"name": agent.name, "role": agent.role,
             "skills": [s.strip() for s in agent.skills.split(",") if s.strip()],
             "tools": [], "gender": agent.gender, "voice": agent.voice},
            agent.status, agent.current_task))
    return payloads


def department_cards(pack: Dict[str, Any],
                     agents: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Department cards in pack order with real agent counts."""
    counts: Dict[str, int] = {}
    for agent in agents:
        counts[agent["department"]] = counts.get(agent["department"], 0) + 1
    cards = []
    seen = set()
    for dept in pack["departments"]:
        seen.add(dept["key"])
        cards.append({"id": dept["key"], "key": dept["key"],
                      "name": dept["name"], "count": counts.get(dept["key"], 0),
                      "color": PALETTE[len(cards) % len(PALETTE)],
                      "x": len(cards) % 4, "y": len(cards) // 4})
    for agent in agents:  # extra tenant agents outside the pack roster
        slug = agent["department"]
        if slug not in seen:
            seen.add(slug)
            cards.append({"id": slug, "key": slug,
                          "name": slug.replace("_", " ").replace("-", " ").title(),
                          "count": counts.get(slug, 0),
                          "color": PALETTE[len(cards) % len(PALETTE)],
                          "x": len(cards) % 4, "y": len(cards) // 4})
    return cards


def kpi_keys(pack: Dict[str, Any]) -> List[str]:
    return [kpi if isinstance(kpi, str) else kpi["key"]
            for kpi in pack.get("kpis", [])]


def _count(db: Session, model: Any, *where: Any) -> int:
    return int(db.scalar(select(func.count()).select_from(model)
                         .where(*where)) or 0)


def _kpi_value(db: Session, tenant: Tenant, kpi: Any) -> Optional[Any]:
    key = kpi if isinstance(kpi, str) else kpi["key"]
    if key == "leads_new":
        return _count(db, Lead, Lead.tenant_id == tenant.id)
    if key == "leads_today":
        start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        return _count(db, Lead, Lead.tenant_id == tenant.id,
                      Lead.created_at >= start)
    if key == "visits_booked":
        from ..visits import SiteVisit
        return _count(db, SiteVisit, SiteVisit.tenant_id == tenant.id,
                      SiteVisit.status != "cancelled")
    if key == "appointments_booked":
        runs = db.scalars(select(WorkflowRun).where(
            WorkflowRun.tenant_id == tenant.id)).all()
        return sum(1 for run in runs
                   if "appointment" in (run.payload or "").lower()
                   and "book" in (run.payload or "").lower())
    if key in ("pending_approvals", "approval_pending", "approvals_waiting"):
        return _count(db, Approval, Approval.tenant_id == tenant.id,
                      Approval.status == "pending")
    if isinstance(kpi, dict):
        source = kpi.get("source")
        if isinstance(source, dict) and source.get("table") == "event_outbox" \
                and source.get("kind"):
            recorded = _count(db, EventOutbox,
                              EventOutbox.tenant_id == tenant.id,
                              EventOutbox.kind == source["kind"])
            # No recorded events yet means the producer is not wired:
            # unknown (None), not a made-up zero.
            return recorded if recorded else None
    return None


def kpis_for(db: Session, tenant: Optional[Tenant],
             pack: Dict[str, Any]) -> Dict[str, Any]:
    """Pack-specific KPI keys; DB counts where recorded, else None."""
    if tenant is None:
        return {key: None for key in kpi_keys(pack)}
    return {(kpi if isinstance(kpi, str) else kpi["key"]):
            _kpi_value(db, tenant, kpi) for kpi in pack.get("kpis", [])}


def pending_payloads(db: Session,
                     tenant: Optional[Tenant]) -> List[Dict[str, Any]]:
    if tenant is None:
        return []
    return [{"thread_id": run.idempotency_key, "run_id": run.id,
             "leads": json.loads(run.payload or "{}").get("lead", {}),
             "next": ["send"]}
            for run in db.scalars(select(WorkflowRun).where(
                WorkflowRun.tenant_id == tenant.id,
                WorkflowRun.status == "running")).all()]


@contextmanager
def _pack_tenant_scope(db: Session, pack_key: str):
    """Seed/read the pack demo tenant under its own tenant binding."""
    from ..db import bind_tenant
    previous_id = db.info.get("tenant_id")
    previous_guard = db.info.get("tenant_guard", False)
    db.info.pop("tenant_id", None)
    db.info.pop("tenant_guard", None)
    try:
        tenant = ensure_pack_demo(db, pack_key)
        if tenant is not None:
            bind_tenant(db, tenant.id)
            tenant = db.get(Tenant, tenant.id)
        yield tenant
    finally:
        if previous_id is None:
            db.info.pop("tenant_id", None)
            db.info.pop("tenant_guard", None)
        else:
            bind_tenant(db, previous_id)
            db.info["tenant_guard"] = previous_guard


def pack_payload(db: Session, pack_key: str) -> Dict[str, Any]:
    """Combined demo payload: company + departments + agents + kpis.

    M-PROD-11 wiring: the company block is enriched (non-empty
    tagline/about/overview_copy), ``services[]`` and the pack-scoped
    ``recent_activity`` feed ride along, and KPI aliases
    (``leads_total`` / ``revenue_amount``) are added beside the pack's
    own KPI keys -- the same helpers /api/company/overview?pack= uses,
    so both surfaces show the same numbers. Imports are local because
    app.company.pack_surface imports this module. Tenant None (pack
    not seeded outside demo mode) degrades honestly: recent_activity
    is [] and the strip aliases are None, never invented numbers.
    """
    from ..company.pack_surface import (enrich_company,
                                        recent_activity_for, services_for)
    from ..reports.pack_kpis import business_strip, with_kpi_aliases
    pack = load_known_pack(pack_key)
    # Callers now arrive bound to their resolved tenant (demo guard);
    # seeding/reading another pack's demo tenant under that binding
    # would trip the tenant guard, so scope to the pack tenant and
    # restore the caller's binding afterwards (same pattern as
    # app.company.pack_surface._pack_tenant_scope).
    with _pack_tenant_scope(db, pack_key) as tenant:
        agents = agent_payloads(db, tenant, pack)
        return {"pack": pack_key,
                "company": enrich_company(pack),
                "services": services_for(pack),
                "departments": department_cards(pack, agents),
                "agents": agents,
                "kpis": with_kpi_aliases(
                    kpis_for(db, tenant, pack),
                    business_strip(db, tenant.id if tenant else None)),
                "recent_activity": recent_activity_for(db, tenant, pack),
                "connectors": [], "templates": {},
                "pending": pending_payloads(db, tenant)}
