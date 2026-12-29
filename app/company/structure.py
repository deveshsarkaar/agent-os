"""Tenant-aware department catalogue built from the tenant's own pack."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..models import Agent, Tenant
from ..packs import PackError, load_pack

# Real-estate onboarding also seeds growth departments that are not part of
# the core real_estate pack roster (app/packs/real_estate.json): Social
# Media, Ads and SEO/AEO/GEO/VEO. They are company seed data, seeded by
# onboarding activation alongside the pack departments, and listed in the
# catalogue so company overview shows them with proper names/counts.
REAL_ESTATE_EXTRA_DEPARTMENTS: List[Dict[str, Any]] = [
    {"key": "social_media", "name": "Social Media", "agents": [
        {"name": "Ishita", "role": "Social Media Manager", "gender": "female",
         "skills": ["social calendar", "community replies"],
         "tools": ["instagram", "facebook"]},
        {"name": "Varun", "role": "Reel Creator", "gender": "male",
         "skills": ["property reels", "short-form video"],
         "tools": ["instagram", "youtube"]},
    ]},
    {"key": "ads", "name": "Ads", "agents": [
        {"name": "Aditi", "role": "Ads Manager", "gender": "female",
         "skills": ["meta ads", "google ads", "lead campaigns"],
         "tools": ["meta_ads", "google_ads"]},
        {"name": "Nikunj", "role": "Performance Marketer", "gender": "male",
         "skills": ["campaign optimisation", "cost per lead"],
         "tools": ["meta_ads", "google_ads"]},
    ]},
    {"key": "seo_aeo_geo_veo", "name": "SEO/AEO/GEO/VEO", "agents": [
        {"name": "Shreya", "role": "SEO/AEO Specialist", "gender": "female",
         "skills": ["seo", "answer engine optimisation", "local listings"],
         "tools": ["cms", "google_business"]},
        {"name": "Mohit", "role": "GEO/VEO Specialist", "gender": "male",
         "skills": ["generative engine optimisation",
                    "video engine optimisation"],
         "tools": ["cms", "youtube"]},
    ]},
]


def extra_departments(pack_key: str) -> List[Dict[str, Any]]:
    """Activation-seeded departments beyond the pack roster, per pack."""
    if pack_key == "real_estate":
        return REAL_ESTATE_EXTRA_DEPARTMENTS
    return []


def department_catalog(tenant: Optional[Tenant],
                       agents: Sequence[Agent] = ()) -> List[Tuple[str, str, int]]:
    """Return (key, display name, expected headcount) for this tenant's pack.

    Empty tenants still show their pack's departments with zero counts. If a
    pack is missing or invalid, only departments that actually have agents are
    returned, so the API never invents a department.
    """
    if tenant is not None and tenant.pack_key:
        try:
            pack = load_pack(tenant.pack_key)
            catalog = [(dept["key"], dept["name"], len(dept.get("agents", [])))
                       for dept in pack.get("departments", [])]
            known = {key for key, _name, _count in catalog}
            present = {agent.department for agent in agents}
            for dept in extra_departments(pack["key"]):
                # Only once activation has actually seeded them; an
                # unactivated/demo tenant keeps its pack departments only.
                if dept["key"] not in known and dept["key"] in present:
                    catalog.append((dept["key"], dept["name"],
                                    len(dept.get("agents", []))))
            return catalog
        except (PackError, ValueError):
            pass
    seen: List[str] = []
    for agent in agents:
        if agent.department not in seen:
            seen.append(agent.department)
    return [(key, key.replace("_", " ").title(), 0) for key in seen]


def department_for(tenant: Optional[Tenant], key: str) -> Optional[str]:
    for dept_key, _name, _count in department_catalog(tenant):
        if dept_key == key:
            return dept_key
    return None
