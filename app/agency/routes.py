"""GET /api/agency — read-only Agency specialist roster, runbooks and playbooks.

The catalogue is static reference data shared by every tenant (like the
industry pack list), so these routes need no tenant context. Business data
never lives here: hiring a specialist is a write on /api/agents.
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Query

from . import catalog

router = APIRouter(prefix="/api/agency", tags=["agency"])


@router.get("/divisions")
def list_divisions() -> Dict[str, Any]:
    return {"divisions": catalog.divisions()}


@router.get("/specialists")
def list_specialists(division: str = "", q: str = "",
                     limit: int = Query(default=50, ge=1, le=200),
                     offset: int = Query(default=0, ge=0)) -> Dict[str, Any]:
    rows = catalog.list_specialists(division=division or None, query=q or None)
    return {"total": len(rows), "limit": limit, "offset": offset,
            "specialists": rows[offset:offset + limit]}


@router.get("/specialists/{slug}")
def specialist_detail(slug: str) -> Dict[str, Any]:
    agent = catalog.get_specialist(slug)
    if agent is None:
        raise HTTPException(status_code=404, detail="unknown specialist")
    return agent


@router.get("/departments/{department}/recommendations")
def department_recommendations(department: str) -> Dict[str, Any]:
    return {"department": department,
            "recommended": catalog.recommended_for_department(department)}


@router.get("/runbooks")
def list_runbooks() -> Dict[str, Any]:
    keys = ("slug", "title", "mode", "duration", "summary")
    return {"runbooks": [{key: row.get(key, "") for key in keys}
                         for row in catalog.runbooks()]}


@router.get("/runbooks/{slug}")
def runbook_detail(slug: str) -> Dict[str, Any]:
    row = catalog.get_runbook(slug)
    if row is None:
        raise HTTPException(status_code=404, detail="unknown runbook")
    return row


@router.get("/playbooks")
def list_playbooks() -> Dict[str, Any]:
    return {"phases": catalog.playbooks(), "guides": catalog.guides()}


@router.get("/playbooks/{slug}")
def playbook_detail(slug: str) -> Dict[str, Any]:
    row = catalog.get_playbook(slug)
    if row is None:
        raise HTTPException(status_code=404, detail="unknown playbook")
    return row


@router.get("/guides/{key}")
def guide_detail(key: str) -> Dict[str, Any]:
    row = catalog.get_guide(key)
    if row is None:
        raise HTTPException(status_code=404, detail="unknown guide")
    return row
