"""Due-follow-up scheduler.

A lead is due when our last outbound message is at least two days old and
the lead has not replied since that outbound.  Each due lead gets one
``followup`` workflow run per day through the orchestrator, keyed by
tenant + lead + date, so re-running the scheduler on the same day reports
the existing run as a duplicate instead of enqueueing a second follow-up.
Nothing here sends a message; the enqueued run is the hand-off.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import Base
from ..leads import Lead
from ..models import EventOutbox, TaskRun, Tenant, WorkflowRun, utcnow
from ..orchestrator import enqueue
from . import LeadTouch

DUE_AFTER = timedelta(days=2)


def _ensure_tables(db: Session) -> None:
    """Lazily create the tables this service touches (checkfirst)."""
    Base.metadata.create_all(bind=db.get_bind(), tables=[
        Tenant.__table__, Lead.__table__, LeadTouch.__table__,
        WorkflowRun.__table__, TaskRun.__table__, EventOutbox.__table__,
    ])


def _aware(value: datetime) -> datetime:
    """Stored timestamps may come back naive (SQLite); treat them as UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _state(db: Session, tenant_id: int, lead_id: int) -> LeadTouch:
    """The lead's touch row, created empty on first use.

    The lead must belong to ``tenant_id``; another tenant's lead is
    indistinguishable from a missing one.
    """
    lead = db.scalar(select(Lead).where(
        Lead.id == lead_id, Lead.tenant_id == tenant_id))
    if lead is None:
        raise ValueError("lead not found for tenant")
    state = db.scalar(select(LeadTouch).where(
        LeadTouch.tenant_id == tenant_id, LeadTouch.lead_id == lead_id))
    if state is None:
        state = LeadTouch(tenant_id=tenant_id, lead_id=lead_id)
        db.add(state)
    return state


def record_outbound(db: Session, tenant_id: int, lead_id: int,
                    at: Optional[datetime] = None) -> LeadTouch:
    """Stamp that we just wrote to the lead (starts the 2-day clock)."""
    _ensure_tables(db)
    state = _state(db, tenant_id, lead_id)
    state.last_outbound_at = _aware(at) if at is not None else utcnow()
    db.commit()
    return state


def record_reply(db: Session, tenant_id: int, lead_id: int,
                 at: Optional[datetime] = None) -> LeadTouch:
    """Stamp that the lead replied (takes the lead out of the due set)."""
    _ensure_tables(db)
    state = _state(db, tenant_id, lead_id)
    state.last_reply_at = _aware(at) if at is not None else utcnow()
    db.commit()
    return state


def due_followups(db: Session, tenant_id: int,
                  now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Enqueue one follow-up run per due lead; return what was enqueued.

    Due = last outbound at least two days before ``now`` and no reply at
    or after that outbound.  Returns ``[{lead_id, run_id, duplicate}]``
    ordered by lead id; ``duplicate`` is True when today's run for the
    lead already existed (same-day re-run, ``run_id`` is that run).
    """
    _ensure_tables(db)
    now = _aware(now) if now is not None else utcnow()
    cutoff = now - DUE_AFTER
    # Join Lead so a state row can never pull in another tenant's lead,
    # and compare timestamps in Python so naive SQLite values and aware
    # values are judged the same way.
    states = db.scalars(
        select(LeadTouch)
        .join(Lead, Lead.id == LeadTouch.lead_id)
        .where(LeadTouch.tenant_id == tenant_id, Lead.tenant_id == tenant_id,
               LeadTouch.last_outbound_at.is_not(None))
        .order_by(LeadTouch.lead_id)).all()
    results: List[Dict[str, Any]] = []
    for state in states:
        outbound = _aware(state.last_outbound_at)
        if outbound > cutoff:
            continue
        if state.last_reply_at is not None and _aware(state.last_reply_at) >= outbound:
            continue
        key = "%d:followup:%d:%s" % (tenant_id, state.lead_id, now.date().isoformat())
        existing = db.scalar(select(WorkflowRun).where(
            WorkflowRun.tenant_id == tenant_id,
            WorkflowRun.idempotency_key == key))
        run = enqueue(db, tenant_id, "followup", {
            "lead_id": state.lead_id,
            "tenant_id": tenant_id,
            "last_outbound_at": outbound.isoformat(),
            "due_date": now.date().isoformat(),
            "reason": "no_reply_2d",
        }, key)
        results.append({"lead_id": state.lead_id, "run_id": run.id,
                        "duplicate": existing is not None})
    return results
