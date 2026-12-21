"""Tenant-aware department catalogue built from the tenant's own pack."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..models import Agent, Tenant
from ..packs import PackError, load_pack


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
            return [(dept["key"], dept["name"], len(dept.get("agents", [])))
                    for dept in pack.get("departments", [])]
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
