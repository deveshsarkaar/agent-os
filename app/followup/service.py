"""Due-follow-up scheduler.

A lead is due when our last outbound message is at least two days old and
the lead has not replied since that outbound.  Each due lead gets one
``followup`` workflow run per day through the orchestrator, keyed by
tenant + lead + date, so re-running the scheduler on the same day reports
the existing run as a duplicate instead of enqueueing a second follow-up.
Nothing here sends a message; the enqueued run is the hand-off.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import Base
from ..leads import Lead
from ..models import AuditEvent, EventOutbox, TaskRun, Tenant, WorkflowRun, utcnow
from ..orchestrator import enqueue
from ..properties import PropertyListing
from ..properties.schema import ensure_tables as _ensure_schema_tables
from ..visits import SiteVisit
from . import (
    FOLLOWUP_CHANNELS,
    FOLLOWUP_OPEN_STATUSES,
    FOLLOWUP_STATUSES,
    FollowUpTask,
    LeadTouch,
)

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


# ---------------------------------------------------------------------------
# Persistent follow-up tasks (explicit broker/agent work queue).
#
# A task is only a stored reminder: creating, completing or marking one
# due never sends anything.  Any outbound message still goes through the
# existing consent/approval path.  Every lookup is tenant-scoped and
# another tenant's lead/visit/task answers as not found.
# ---------------------------------------------------------------------------
MAX_LIMIT = 200


class FollowUpError(Exception):
    """Base class for follow-up task domain errors."""


class NotFoundError(FollowUpError):
    """Lead/visit/task missing or owned by another tenant."""


class ConflictError(FollowUpError):
    """Task already in a terminal state that blocks this transition."""


class ValidationError(FollowUpError):
    """Field values failed domain validation (-> 422)."""


def ensure_task_tables(db: Session) -> None:
    """Create missing tables / add missing columns for follow-up tasks."""
    _ensure_schema_tables(db.get_bind(), [
        Tenant.__table__, Lead.__table__, PropertyListing.__table__,
        SiteVisit.__table__, LeadTouch.__table__, FollowUpTask.__table__,
        AuditEvent.__table__, EventOutbox.__table__,
    ])


def _as_naive_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    return _aware(value).astimezone(timezone.utc).isoformat()


def followup_dict(task: FollowUpTask) -> Dict[str, Any]:
    return {
        "id": task.id,
        "tenant_id": task.tenant_id,
        "lead_id": task.lead_id,
        "visit_id": task.visit_id,
        "title": task.title,
        "note": task.note or "",
        "channel": task.channel or "whatsapp",
        "status": task.status or "pending",
        "due_at": _iso(task.due_at),
        "idempotency_key": task.idempotency_key,
        "completed_at": _iso(task.completed_at),
        "created_at": _iso(task.created_at),
        "updated_at": _iso(task.updated_at or task.created_at),
    }


def _emit(db: Session, tenant_id: int, action: str, task: FollowUpTask) -> None:
    payload = {"followup_id": task.id, "lead_id": task.lead_id,
               "visit_id": task.visit_id, "status": task.status,
               "due_at": _iso(task.due_at)}
    db.add(AuditEvent(tenant_id=tenant_id, actor="api", action=action,
                       target="followup:%d" % task.id,
                       meta=json.dumps(payload, ensure_ascii=False)))
    db.add(EventOutbox(tenant_id=tenant_id, kind=action,
                       payload=json.dumps(payload, ensure_ascii=False)))


def _get_task(db: Session, tenant_id: int, task_id: int) -> FollowUpTask:
    task = db.scalar(select(FollowUpTask).where(
        FollowUpTask.id == task_id, FollowUpTask.tenant_id == tenant_id))
    if task is None:
        raise NotFoundError("follow-up not found")
    return task


def create_followup(
    db: Session,
    tenant_id: int,
    *,
    lead_id: int,
    due_at: datetime,
    visit_id: Optional[int] = None,
    title: str = "Follow up",
    note: str = "",
    channel: str = "whatsapp",
    idempotency_key: Optional[str] = None,
) -> Tuple[FollowUpTask, bool]:
    """Create a task; return ``(task, created)``.

    Same tenant + idempotency key returns the existing task with
    ``created=False`` (safe client retry), whatever its current status.
    A past ``due_at`` is allowed: the task is simply due immediately.
    """
    ensure_task_tables(db)
    channel = (channel or "whatsapp").strip().lower()
    if channel not in FOLLOWUP_CHANNELS:
        raise ValidationError(
            "channel must be one of: " + ", ".join(FOLLOWUP_CHANNELS))
    title = (title or "").strip() or "Follow up"
    key = (idempotency_key or "").strip() or uuid.uuid4().hex
    if len(key) > 160:
        raise ValidationError("idempotency_key is too long")

    existing = db.scalar(select(FollowUpTask).where(
        FollowUpTask.tenant_id == tenant_id,
        FollowUpTask.idempotency_key == key))
    if existing is not None:
        return existing, False

    lead = db.scalar(select(Lead).where(
        Lead.id == lead_id, Lead.tenant_id == tenant_id))
    if lead is None:
        raise NotFoundError("lead not found")
    if visit_id is not None:
        visit = db.scalar(select(SiteVisit).where(
            SiteVisit.id == visit_id, SiteVisit.tenant_id == tenant_id))
        if visit is None:
            raise NotFoundError("visit not found")
        if visit.lead_id != lead_id:
            raise ValidationError("visit does not belong to this lead")

    task = FollowUpTask(
        tenant_id=tenant_id, lead_id=lead_id, visit_id=visit_id,
        title=title[:200], note=(note or "").strip()[:2000], channel=channel,
        status="pending", due_at=_as_naive_utc(due_at), idempotency_key=key)
    db.add(task)
    try:
        db.flush()
        _emit(db, tenant_id, "followup.created", task)
        db.commit()
    except IntegrityError:  # twin create with the same key won the race
        db.rollback()
        winner = db.scalar(select(FollowUpTask).where(
            FollowUpTask.tenant_id == tenant_id,
            FollowUpTask.idempotency_key == key))
        if winner is None:
            raise
        return winner, False
    return task, True


def get_followup(db: Session, tenant_id: int, task_id: int) -> FollowUpTask:
    ensure_task_tables(db)
    return _get_task(db, tenant_id, task_id)


def list_followups(
    db: Session,
    tenant_id: int,
    *,
    view: str = "all",
    status: Optional[str] = None,
    lead_id: Optional[int] = None,
    visit_id: Optional[int] = None,
    now: Optional[datetime] = None,
    limit: int = 100,
    offset: int = 0,
) -> Tuple[List[FollowUpTask], int]:
    """This tenant's tasks, earliest due first, with total count.

    ``view='due'`` = open tasks due at/before ``now``; ``view='upcoming'``
    = open tasks due after ``now``; ``view='all'`` = everything (combine
    with ``status`` for an exact state).
    """
    ensure_task_tables(db)
    if view not in ("all", "due", "upcoming"):
        raise ValidationError("view must be one of: all, due, upcoming")
    if status is not None and status not in FOLLOWUP_STATUSES:
        raise ValidationError(
            "status must be one of: " + ", ".join(FOLLOWUP_STATUSES))
    limit = max(1, min(int(limit), MAX_LIMIT))
    offset = max(0, int(offset))
    moment = _as_naive_utc(now) if now is not None else _as_naive_utc(utcnow())
    stmt = select(FollowUpTask).where(FollowUpTask.tenant_id == tenant_id)
    if view == "due":
        stmt = stmt.where(FollowUpTask.status.in_(FOLLOWUP_OPEN_STATUSES),
                          FollowUpTask.due_at <= moment)
    elif view == "upcoming":
        stmt = stmt.where(FollowUpTask.status.in_(FOLLOWUP_OPEN_STATUSES),
                          FollowUpTask.due_at > moment)
    if status:
        stmt = stmt.where(FollowUpTask.status == status)
    if lead_id is not None:
        stmt = stmt.where(FollowUpTask.lead_id == lead_id)
    if visit_id is not None:
        stmt = stmt.where(FollowUpTask.visit_id == visit_id)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(stmt.order_by(FollowUpTask.due_at, FollowUpTask.id)
                      .limit(limit).offset(offset)).all()
    return list(rows), total


def complete_followup(db: Session, tenant_id: int, task_id: int,
                      note: str = "") -> FollowUpTask:
    ensure_task_tables(db)
    task = _get_task(db, tenant_id, task_id)
    if task.status == "completed":
        return task  # idempotent
    if task.status == "cancelled":
        raise ConflictError("a cancelled follow-up cannot be completed")
    task.status = "completed"
    task.completed_at = _as_naive_utc(utcnow())
    if note:
        task.note = note.strip()[:2000]
    db.flush()
    _emit(db, tenant_id, "followup.completed", task)
    db.commit()
    return task


def cancel_followup(db: Session, tenant_id: int, task_id: int,
                    note: str = "") -> FollowUpTask:
    ensure_task_tables(db)
    task = _get_task(db, tenant_id, task_id)
    if task.status == "cancelled":
        return task  # idempotent
    if task.status == "completed":
        raise ConflictError("a completed follow-up cannot be cancelled")
    task.status = "cancelled"
    if note:
        task.note = note.strip()[:2000]
    db.flush()
    _emit(db, tenant_id, "followup.cancelled", task)
    db.commit()
    return task


def reschedule_followup(db: Session, tenant_id: int, task_id: int,
                        due_at: datetime) -> FollowUpTask:
    """Move an open task to a new due time (past = due immediately)."""
    ensure_task_tables(db)
    task = _get_task(db, tenant_id, task_id)
    if task.status not in FOLLOWUP_OPEN_STATUSES:
        raise ConflictError(
            "only an open follow-up can be rescheduled (status is %s)" % task.status)
    task.due_at = _as_naive_utc(due_at)
    task.status = "pending"
    db.flush()
    _emit(db, tenant_id, "followup.rescheduled", task)
    db.commit()
    return task


def mark_due(db: Session, tenant_id: Optional[int] = None,
             now: Optional[datetime] = None) -> List[FollowUpTask]:
    """Deterministically flip pending tasks at/past due to ``due``.

    One bounded query, no loop over time, no sending: each flipped task
    gets an audit + outbox event (``followup.due``) for the approval-
    gated sender to pick up.  Re-running at the same ``now`` flips
    nothing.  ``tenant_id=None`` is the system/scheduler sweep across
    tenants; pass a tenant for a tenant-scoped sweep.
    """
    ensure_task_tables(db)
    moment = _as_naive_utc(now) if now is not None else _as_naive_utc(utcnow())
    stmt = select(FollowUpTask).where(
        FollowUpTask.status == "pending", FollowUpTask.due_at <= moment)
    if tenant_id is not None:
        stmt = stmt.where(FollowUpTask.tenant_id == tenant_id)
    candidates = list(db.scalars(
        stmt.order_by(FollowUpTask.due_at, FollowUpTask.id)).all())
    flipped: List[FollowUpTask] = []
    for task in candidates:
        # Conditional flip: a concurrent sweep that already moved this
        # task makes rowcount 0, so the due event is emitted once.
        result = db.execute(
            update(FollowUpTask)
            .where(FollowUpTask.id == task.id,
                   FollowUpTask.status == "pending")
            .values(status="due"))
        if result.rowcount == 1:
            task.status = "due"
            _emit(db, task.tenant_id, "followup.due", task)
            flipped.append(task)
    if flipped:
        db.commit()
    return flipped
