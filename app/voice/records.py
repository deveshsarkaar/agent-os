"""Call records for the voice worker tools (MUSE-VOICE-03).

The LiveKit worker tools ``book_site_visit`` and ``hand_over`` POST to
``/api/voice/visit`` and ``/api/voice/handover``.  Those endpoints did
not exist, so call outcomes were stored nowhere.  This module writes
them as real rows in the models the dashboard already reads:

- visit    -> a ``workflow_runs`` row (``voice_site_visit``, queued for
  the human team to confirm; payload carries project/when/name/phone).
  A ``site_visits`` row is not used: it requires a lead id, a property
  id and a parsed slot datetime, none of which a caller gives on a
  call (project and time arrive as spoken text).  Inventing lead or
  property rows to satisfy those keys would fake inventory.
- handover -> a ``workflow_runs`` row (``voice_handover``, waiting)
  plus a pending ``approvals`` row, so a human picks it up from the
  existing approval queue.  The approval asks a human to take over;
  it promises no price, discount or approval to the caller.

``agent_id`` has no column on either model, so the validated agent id
(and name) is stored structured in the run payload JSON, the same
place other run facts live.  Only an agent inside the demo tenant is
attached; an unknown or other-tenant id is ignored (stored as null)
rather than crashing the call or leaking another tenant.  Records are
demo-tenant scoped like the token endpoint: the worker serves the
demo tenant, and these writes are the call record itself, so they
store even though demo reads elsewhere are read-only.
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import bind_tenant
from ..models import Agent, Approval, AuditEvent, EventOutbox, WorkflowRun
from .named import demo_tenant_id

VISIT_WORKFLOW = "voice_site_visit"
HANDOVER_WORKFLOW = "voice_handover"


class DemoTenantMissing(LookupError):
    """No demo tenant row to scope the record to (maps to HTTP 404)."""


def _scope(db: Session) -> int:
    tenant_id = demo_tenant_id(db)
    if tenant_id is None:
        raise DemoTenantMissing("demo tenant not found")
    return bind_tenant(db, tenant_id)


def _valid_agent(db: Session, tenant_id: int,
                 agent_id: Optional[int]) -> Optional[Agent]:
    """The agent only if it belongs to this tenant; else None.

    Unknown and cross-tenant ids look identical here, so nothing about
    other tenants leaks and the call record still stores.
    """
    if agent_id is None:
        return None
    return db.scalar(select(Agent).where(
        Agent.id == agent_id, Agent.tenant_id == tenant_id))


def _record(db: Session, tenant_id: int, workflow_key: str, status: str,
            payload: Dict[str, Any], agent: Optional[Agent],
            action: str) -> WorkflowRun:
    payload = dict(payload)
    payload["agent_id"] = agent.id if agent is not None else None
    payload["agent_name"] = agent.name if agent is not None else None
    payload["source"] = "voice"
    run = WorkflowRun(
        tenant_id=tenant_id, workflow_key=workflow_key, status=status,
        idempotency_key="voice:%s" % uuid.uuid4().hex,
        payload=json.dumps(payload, ensure_ascii=False))
    db.add(run)
    db.flush()
    actor = ("agent:%s" % agent.id) if agent is not None else "voice-worker"
    db.add(AuditEvent(tenant_id=tenant_id, actor=actor, action=action,
                      target=str(run.id),
                      meta=json.dumps({"agent_id": payload["agent_id"]})))
    db.add(EventOutbox(tenant_id=tenant_id, kind=action,
                       payload=json.dumps(
                           {"run_id": run.id,
                            "agent_id": payload["agent_id"]},
                           ensure_ascii=False)))
    return run


def record_visit(db: Session, project: str, when: str, name: str = "",
                 phone: str = "", agent_id: Optional[int] = None,
                 extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Store a caller-agreed site visit; human team confirms after."""
    tenant_id = _scope(db)
    agent = _valid_agent(db, tenant_id, agent_id)
    payload: Dict[str, Any] = {
        "kind": "site_visit",
        "outcome": "visit_booked",
        "visit_booked": True,
        "confirmation_pending": True,
        "project": project.strip(),
        "when": when.strip(),
        "name": (name or "").strip(),
        "phone": (phone or "").strip(),
    }
    if extra:
        payload["extra"] = extra
    run = _record(db, tenant_id, VISIT_WORKFLOW, "queued", payload,
                  agent, "voice.visit_booked")
    db.commit()
    db.refresh(run)
    return {"id": run.id, "type": "site_visit", "status": run.status,
            "agent_id": agent.id if agent is not None else None}


def record_handover(db: Session, reason: str,
                    agent_id: Optional[int] = None,
                    extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Store a human handover and queue it for a person to pick up."""
    tenant_id = _scope(db)
    agent = _valid_agent(db, tenant_id, agent_id)
    payload: Dict[str, Any] = {
        "kind": "handover",
        "reason": reason.strip(),
        "human_takeover_pending": True,
    }
    if extra:
        payload["extra"] = extra
    run = _record(db, tenant_id, HANDOVER_WORKFLOW, "waiting", payload,
                  agent, "voice.handover")
    # Approval.reason is String(300) and existing code stores step
    # metadata JSON there; the full reason stays in the run payload.
    approval = Approval(
        tenant_id=tenant_id, run_id=run.id, status="pending",
        reason=json.dumps(
            {"step": "voice_handover",
             "payload": {"agent_id": agent.id if agent else None,
                         "reason": reason.strip()[:160]},
             "requested_by": "voice-worker"}, ensure_ascii=False))
    db.add(approval)
    db.commit()
    db.refresh(run)
    db.refresh(approval)
    return {"id": run.id, "type": "handover", "status": run.status,
            "approval_id": approval.id,
            "agent_id": agent.id if agent is not None else None}
