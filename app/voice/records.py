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

``agent_id`` and ``lead_id`` have no column on either model, so the
validated ids (and names) are stored structured in the run payload
JSON, the same place other run facts live.  Only an agent/lead inside
the demo tenant is attached; an unknown or other-tenant id is ignored
(stored as null) rather than crashing the call or leaking another
tenant.  Records are demo-tenant scoped like the token endpoint: the
worker serves the demo tenant, and these writes are the call record
itself, so they store even though demo reads elsewhere are read-only.

Idempotency (M-PROD-01): a duplicate booking must not create a second
row.  An explicit ``idempotency_key`` from the worker always wins
(hashed into the run's unique ``(tenant_id, idempotency_key)``).
Without one, a visit with a phone number dedupes deterministically on
tenant + phone digits + normalized project + normalized when, so a
worker retry or a repeated tool call returns the existing record id
with ``duplicate: true``.  A visit with neither key nor phone cannot
be deduped safely (distinct callers may book the same slot), so it
stores fresh.  Handovers dedupe only on an explicit key: two
handovers with the same reason can be legitimate separate calls.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from typing import Any, Dict, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import bind_tenant
from ..leads import Lead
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


def _valid_lead(db: Session, tenant_id: int,
                lead_id: Optional[int]) -> Optional[Lead]:
    """The lead only if it belongs to this tenant; else None."""
    if lead_id is None:
        return None
    return db.scalar(select(Lead).where(
        Lead.id == lead_id, Lead.tenant_id == tenant_id))


def _norm_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def _phone_digits(value: str) -> str:
    return re.sub(r"\D", "", value or "")


def _visit_key(tenant_id: int, project: str, when: str, phone: str,
               explicit: Optional[str]) -> str:
    if explicit and explicit.strip():
        digest = hashlib.sha256(
            ("visit|%s" % explicit.strip()).encode()).hexdigest()
        return "voice:visit:key:%s" % digest
    digits = _phone_digits(phone)
    if digits:
        raw = "|".join([str(tenant_id), digits, _norm_text(project),
                        _norm_text(when)])
        return "voice:visit:%s" % hashlib.sha256(raw.encode()).hexdigest()
    return "voice:%s" % uuid.uuid4().hex


def _handover_key(explicit: Optional[str]) -> str:
    if explicit and explicit.strip():
        digest = hashlib.sha256(
            ("handover|%s" % explicit.strip()).encode()).hexdigest()
        return "voice:handover:key:%s" % digest
    return "voice:%s" % uuid.uuid4().hex


def _existing(db: Session, tenant_id: int,
              idempotency_key: str) -> Optional[WorkflowRun]:
    return db.scalar(select(WorkflowRun).where(
        WorkflowRun.tenant_id == tenant_id,
        WorkflowRun.idempotency_key == idempotency_key))


def _stored_ids(run: WorkflowRun) -> Tuple[Optional[int], Optional[int]]:
    try:
        payload = json.loads(run.payload or "{}")
    except ValueError:
        return None, None
    agent_id = payload.get("agent_id")
    lead_id = payload.get("lead_id")
    return (agent_id if isinstance(agent_id, int) else None,
            lead_id if isinstance(lead_id, int) else None)


def _record(db: Session, tenant_id: int, workflow_key: str, status: str,
            payload: Dict[str, Any], agent: Optional[Agent],
            lead: Optional[Lead], action: str,
            idempotency_key: str) -> Tuple[WorkflowRun, bool]:
    """Insert the run, or return the existing one for a duplicate key.

    Returns ``(run, duplicate)``.  Audit/outbox fire only on insert.
    """
    existing = _existing(db, tenant_id, idempotency_key)
    if existing is not None:
        return existing, True
    payload = dict(payload)
    payload["agent_id"] = agent.id if agent is not None else None
    payload["agent_name"] = agent.name if agent is not None else None
    payload["lead_id"] = lead.id if lead is not None else None
    payload["lead_name"] = lead.name if lead is not None else None
    payload["source"] = "voice"
    run = WorkflowRun(
        tenant_id=tenant_id, workflow_key=workflow_key, status=status,
        idempotency_key=idempotency_key,
        payload=json.dumps(payload, ensure_ascii=False))
    db.add(run)
    try:
        db.flush()
    except IntegrityError:
        # Concurrent duplicate won the unique constraint; return theirs.
        db.rollback()
        existing = _existing(db, tenant_id, idempotency_key)
        if existing is None:
            raise
        return existing, True
    actor = ("agent:%s" % agent.id) if agent is not None else "voice-worker"
    meta = {"agent_id": payload["agent_id"], "lead_id": payload["lead_id"]}
    db.add(AuditEvent(tenant_id=tenant_id, actor=actor, action=action,
                      target=str(run.id), meta=json.dumps(meta)))
    db.add(EventOutbox(tenant_id=tenant_id, kind=action,
                       payload=json.dumps(
                           {"run_id": run.id, **meta},
                           ensure_ascii=False)))
    return run, False


def record_visit(db: Session, project: str, when: str, name: str = "",
                 phone: str = "", agent_id: Optional[int] = None,
                 lead_id: Optional[int] = None,
                 idempotency_key: Optional[str] = None,
                 extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Store a caller-agreed site visit; human team confirms after.

    A duplicate (same explicit key, or same tenant+phone+project+when)
    returns the existing record id with ``duplicate: true`` and writes
    no second row.
    """
    tenant_id = _scope(db)
    agent = _valid_agent(db, tenant_id, agent_id)
    lead = _valid_lead(db, tenant_id, lead_id)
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
    key = _visit_key(tenant_id, project, when, phone, idempotency_key)
    run, duplicate = _record(db, tenant_id, VISIT_WORKFLOW, "queued",
                             payload, agent, lead, "voice.visit_booked",
                             key)
    db.commit()
    db.refresh(run)
    stored_agent, stored_lead = _stored_ids(run)
    return {"id": run.id, "type": "site_visit", "status": run.status,
            "agent_id": stored_agent, "lead_id": stored_lead,
            "duplicate": duplicate}


def record_handover(db: Session, reason: str,
                    agent_id: Optional[int] = None,
                    lead_id: Optional[int] = None,
                    idempotency_key: Optional[str] = None,
                    extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Store a human handover and queue it for a person to pick up.

    Dedupes only on an explicit ``idempotency_key``; a duplicate
    returns the existing run and approval ids, no second rows.
    """
    tenant_id = _scope(db)
    agent = _valid_agent(db, tenant_id, agent_id)
    lead = _valid_lead(db, tenant_id, lead_id)
    payload: Dict[str, Any] = {
        "kind": "handover",
        "reason": reason.strip(),
        "human_takeover_pending": True,
    }
    if extra:
        payload["extra"] = extra
    run, duplicate = _record(db, tenant_id, HANDOVER_WORKFLOW, "waiting",
                             payload, agent, lead, "voice.handover",
                             _handover_key(idempotency_key))
    if duplicate:
        approval = db.scalar(select(Approval).where(
            Approval.tenant_id == tenant_id,
            Approval.run_id == run.id).order_by(Approval.id))
        db.commit()
        stored_agent, stored_lead = _stored_ids(run)
        return {"id": run.id, "type": "handover", "status": run.status,
                "approval_id": approval.id if approval else None,
                "agent_id": stored_agent, "lead_id": stored_lead,
                "duplicate": True}
    # Approval.reason is String(300) and existing code stores step
    # metadata JSON there; the full reason stays in the run payload.
    approval = Approval(
        tenant_id=tenant_id, run_id=run.id, status="pending",
        reason=json.dumps(
            {"step": "voice_handover",
             "payload": {"agent_id": agent.id if agent else None,
                         "lead_id": lead.id if lead else None,
                         "reason": reason.strip()[:160]},
             "requested_by": "voice-worker"}, ensure_ascii=False))
    db.add(approval)
    db.commit()
    db.refresh(run)
    db.refresh(approval)
    return {"id": run.id, "type": "handover", "status": run.status,
            "approval_id": approval.id,
            "agent_id": agent.id if agent is not None else None,
            "lead_id": lead.id if lead is not None else None,
            "duplicate": False}
