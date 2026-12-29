"""Pack-aware company surface (M-PROD-10).

``/api/company/workforce?pack=`` and ``/api/company/overview?pack=``
serve the requested pack's own departments/agents -- the same source
``/api/industry-demo`` uses (``app.demo.industries``) -- instead of
always returning the Ghar Leads real-estate roster. No pack keeps the
legacy default exactly as before (handled in routes).

Also home of the pack ``services[]`` / ``about`` / ``overview_copy``
helpers and the pack-scoped ``recent_activity`` feed, so the
industry-demo payload (built in app/demo, outside this fence) can be
wired to the same fields with a three-line follow-up.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..demo.industries import (UnknownPackError, agent_payloads,
                               company_profile_for, department_cards,
                               ensure_pack_demo, kpis_for, load_known_pack)
from ..leads import Lead
from ..models import Approval, Tenant, WorkflowRun
from ..reports.pack_kpis import business_strip, with_kpi_aliases

__all__ = ["UnknownPackError", "services_for", "enrich_company",
           "recent_activity_for", "pack_workforce", "pack_overview"]

_ICON_BY_KEYWORD = [
    ("lead", "users"), ("call", "phone"), ("follow", "bell"),
    ("crm", "database"), ("outreach", "send"), ("content", "pen"),
    ("front", "bell"), ("appoint", "calendar"), ("bill", "receipt"),
    ("care", "heart"), ("nurs", "heart"), ("review", "star"),
    ("sales", "trending-up"), ("support", "help-circle"),
    ("research", "search"), ("social", "share"), ("ads", "megaphone"),
    ("seo", "search"),
]


def _icon(key: str) -> str:
    lowered = (key or "").lower()
    for keyword, icon in _ICON_BY_KEYWORD:
        if keyword in lowered:
            return icon
    return "briefcase"


def services_for(pack: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Services[] for a pack: key/title/desc/icon, from pack config.

    Explicit ``services`` in the pack config wins; otherwise services
    are derived from the pack's own activities, else its departments
    (roles listed). Nothing is borrowed from another pack.
    """
    explicit = pack.get("services")
    if explicit:
        return [{"key": s["key"], "title": s["title"],
                 "desc": s.get("desc", ""),
                 "icon": s.get("icon") or _icon(s["key"])}
                for s in explicit]
    activities = pack.get("activities") or []
    if activities:
        services = []
        for activity in activities:
            if not isinstance(activity, dict):
                continue
            key = activity.get("slug") or activity.get("key") or ""
            title = activity.get("name") or activity.get("title") or ""
            if not key or not title:
                continue
            dept = (activity.get("departments") or [""])[0]
            services.append({
                "key": key, "title": title,
                "desc": activity.get("action") or activity.get("desc")
                        or title,
                "icon": _icon(dept or key)})
            if len(services) >= 6:
                break
        if services:
            return services
    services = []
    for dept in pack.get("departments", []):
        roles = ", ".join(spec["role"] for spec in dept.get("agents", []))
        services.append({
            "key": dept["key"], "title": dept["name"],
            "desc": "%s team: %s." % (dept["name"], roles) if roles
                    else "%s team." % dept["name"],
            "icon": _icon(dept["key"])})
    return services


def enrich_company(pack: Dict[str, Any]) -> Dict[str, Any]:
    """Company block with non-empty tagline/about/overview_copy/services."""
    company = company_profile_for(pack)
    dept_names = [dept["name"] for dept in pack.get("departments", [])]
    about = pack.get("about") or (
        "%s demo office: an AI workforce for %s, with %s departments "
        "(%s) handling enquiries, follow-ups and approvals under human "
        "supervision." % (pack["name"], pack["name"].lower(),
                          len(dept_names), ", ".join(dept_names)))
    company["tagline"] = company.get("tagline") or (
        "%s, handled by your AI workforce" % pack["name"])
    company["about"] = about
    company["overview_copy"] = about
    company["services"] = services_for(pack)
    return company


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def recent_activity_for(db: Session, tenant: Optional[Tenant],
                        pack: Dict[str, Any],
                        limit: int = 10) -> List[Dict[str, Any]]:
    """Recent activity from the pack demo tenant's own rows only.

    Empty list when the tenant has no rows yet -- never fabricated,
    never another pack's activity. Department tags come from the
    pack's own department keys.
    """
    if tenant is None:
        return []
    dept_keys = [dept["key"] for dept in pack.get("departments", [])]
    lead_dept = next((k for k in dept_keys
                      if "lead" in k or "front" in k or "sales" in k),
                     dept_keys[0] if dept_keys else "")
    approval_dept = next((k for k in dept_keys
                          if "crm" in k or "sales" in k or "bill" in k),
                         lead_dept)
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

    for lead in db.scalars(select(Lead).where(Lead.tenant_id == tenant.id)
                           .order_by(Lead.created_at.desc())
                           .limit(limit)).all():
        add("lead", "New lead: %s" % lead.name, lead_dept, lead.created_at)
    for run in db.scalars(select(WorkflowRun).where(
            WorkflowRun.tenant_id == tenant.id)
            .order_by(WorkflowRun.created_at.desc()).limit(limit)).all():
        department = next((k for k in dept_keys
                           if k in run.workflow_key), lead_dept)
        add(run.workflow_key,
            "%s run %s" % (run.workflow_key.replace("_", " ").title(),
                           run.status),
            department, run.created_at)
    for approval in db.scalars(select(Approval).where(
            Approval.tenant_id == tenant.id)
            .order_by(Approval.created_at.desc()).limit(limit)).all():
        add("approval", approval.reason or "Approval %s" % approval.status,
            approval_dept, approval.created_at)
    rows.sort(key=lambda row: row["created_at"] or "", reverse=True)
    return rows[:limit]


@contextmanager
def _pack_tenant_scope(db: Session,
                       pack_key: str) -> Iterator[Optional[Tenant]]:
    """Seed/read the pack demo tenant under its own tenant binding.

    The company routes arrive bound to the caller's (demo) tenant;
    seeding another pack's demo tenant under that binding would trip
    the tenant guard. Seed in system context (like industry-demo,
    which has no tenant binding), then bind to the pack tenant for
    the reads and restore the caller's binding afterwards.
    """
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


def _pack_agents(db: Session, tenant: Optional[Tenant],
                 pack: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Pack roster only -- extra tenant agents never leak across packs."""
    dept_keys = {dept["key"] for dept in pack.get("departments", [])}
    return [agent for agent in agent_payloads(db, tenant, pack)
            if agent["department"] in dept_keys]


def pack_workforce(db: Session, pack_key: str,
                   limit: int = 200) -> Dict[str, Any]:
    """Workforce payload for one pack (same shape as the default)."""
    pack = load_known_pack(pack_key)
    with _pack_tenant_scope(db, pack_key) as tenant:
        return _pack_workforce(db, pack, tenant, limit)


def _pack_workforce(db: Session, pack: Dict[str, Any],
                    tenant: Optional[Tenant],
                    limit: int) -> Dict[str, Any]:
    pack_key = pack["key"]
    agents = _pack_agents(db, tenant, pack)
    cards = [card for card in department_cards(pack, agents)
             if card["key"] in {d["key"] for d in pack["departments"]}]
    departments = []
    for card in cards:
        rows = [a for a in agents if a["department"] == card["key"]]
        departments.append({
            "key": card["key"], "name": card["name"],
            "count": len(rows),
            "working": sum(1 for a in rows
                           if a["status"] in ("working", "busy", "running")),
            "idle": sum(1 for a in rows if a["status"] == "idle"),
            "online": sum(1 for a in rows if a["status"] != "offline")})
    employees = [{
        "id": agent["id"], "name": agent["name"], "role": agent["role"],
        "department": agent["department"], "status": agent["status"],
        "current_task": agent["current_task"],
        "gender": agent["gender"], "voice": agent["voice"],
        "last_active": None} for agent in agents[:limit]]
    strip = business_strip(db, tenant.id if tenant else None)
    return {
        "pack": pack_key,
        "company": enrich_company(pack),
        "summary": {
            "total": len(agents),
            "working": sum(1 for a in agents
                           if a["status"] in ("working", "busy", "running")),
            "idle": sum(1 for a in agents if a["status"] == "idle"),
            "online": sum(1 for a in agents if a["status"] != "offline")},
        "departments": departments,
        "employees": employees,
        "agents": agents[:limit],
        "services": services_for(pack),
        "kpis": with_kpi_aliases(kpis_for(db, tenant, pack), strip),
        "recent_activity": recent_activity_for(db, tenant, pack),
    }


def pack_overview(db: Session, pack_key: str,
                  days: int = 30) -> Dict[str, Any]:
    """Overview payload for one pack (same shape as the default)."""
    pack = load_known_pack(pack_key)
    with _pack_tenant_scope(db, pack_key) as tenant:
        return _pack_overview(db, pack, tenant, days)


def _pack_overview(db: Session, pack: Dict[str, Any],
                   tenant: Optional[Tenant],
                   days: int) -> Dict[str, Any]:
    pack_key = pack["key"]
    agents = _pack_agents(db, tenant, pack)
    dept_keys = {dept["key"] for dept in pack["departments"]}
    if tenant is not None:
        # Reuse the default overview math on the pack's own tenant,
        # then replace identity/departments/activity with pack ones.
        from .routes import build_overview
        payload = build_overview(db, tenant.id, days)
        payload["departments"] = [
            dept for dept in payload["departments"]
            if dept["key"] in dept_keys]
        seen = {dept["key"] for dept in payload["departments"]}
        for dept in pack["departments"]:
            if dept["key"] not in seen:
                rows = [a for a in agents
                        if a["department"] == dept["key"]]
                payload["departments"].append({
                    "key": dept["key"], "name": dept["name"],
                    "count": len(rows), "online": len(rows),
                    "working": 0})
    else:
        strip = business_strip(db, None)
        payload = {
            "departments": [{
                "key": dept["key"], "name": dept["name"],
                "count": sum(1 for a in agents
                             if a["department"] == dept["key"]),
                "online": sum(1 for a in agents
                              if a["department"] == dept["key"]),
                "working": 0} for dept in pack["departments"]],
            "business": {**strip, "revenue_growth_pct": None,
                         "leads_growth_pct": None, "leads_by_day": []},
            "campaigns": {"active_count": 0, "running_count": 0,
                          "items": []},
            "quick_actions": [],
        }
    strip = business_strip(db, tenant.id if tenant else None)
    # Business strip keys are the pack tenant's real numbers (or null).
    payload["business"]["leads_total"] = strip["leads_total"]
    payload["business"]["revenue_amount"] = strip["revenue_amount"]
    payload["pack"] = pack_key
    payload["company"] = enrich_company(pack)
    payload["services"] = services_for(pack)
    payload["agents"] = agents
    payload["kpis"] = with_kpi_aliases(kpis_for(db, tenant, pack), strip)
    payload["recent_activity"] = recent_activity_for(db, tenant, pack)
    return payload
