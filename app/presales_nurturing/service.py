"""Tenant-scoped queue persistence for presales nurturing (P2 3+5+6).

Queued touches reuse the existing ``follow_up_tasks`` table
(app.followup) instead of adding a new tenant table, so no schema,
RLS-registry (app.db.RLS_TENANT_TABLES) or Postgres-cutover count
changes are needed.  The presales payload (kind, template, fresh
reason, approval state) rides in the task ``note`` as JSON, the same
no-schema-change trick app.approvals.service uses for its reason.

Nothing here sends anything.  Enqueueing creates ``pending`` tasks in
``approval_status="pending"``; approving only flips that marker so a
human/channel adapter may act later through the existing consent
path, and rejecting cancels the task.  Lead pipeline status is never
changed here -- in particular a recycled ``lost`` lead stays ``lost``
(terminal in app.leads.status) until a human explicitly reopens it.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import Base
from ..followup import FollowUpTask
from ..leads import Lead
from ..models import AuditEvent, Tenant
from . import planner

KINDS = ("nurture", "cold_outreach", "recycling")


class NotFoundError(LookupError):
    """Lead/task missing for this tenant (indistinguishable by design)."""


class ValidationError(ValueError):
    """Caller input the planner cannot queue."""


def _ensure_tables(db: Session) -> None:
    # FollowUpTask.visit_id references site_visits, so that table (and
    # properties, which it references) must exist before create_all.
    from ..properties import PropertyListing
    from ..visits import SiteVisit

    Base.metadata.create_all(bind=db.get_bind(), tables=[
        Tenant.__table__, Lead.__table__, PropertyListing.__table__,
        SiteVisit.__table__, FollowUpTask.__table__, AuditEvent.__table__,
    ])


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def lead_dict(lead: Lead, overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Planner view of a Lead row plus caller-recorded preferences.

    ``Lead`` has no locality/bhk/opt-out/last-contact columns, so those
    recorded preferences arrive as ``overrides`` (from CRM/import data
    the caller already holds); identity fields always come from the
    tenant-scoped row and cannot be overridden.
    """
    data: Dict[str, Any] = {
        "id": lead.id, "name": lead.name, "phone": lead.phone,
        "status": lead.status or "new", "budget": lead.budget,
        "created_at": _aware(lead.created_at),
        "last_contact_at": _aware(lead.status_changed_at),
    }
    for key, value in (overrides or {}).items():
        if key not in ("id", "phone", "status"):
            data[key] = value
    return data


def _tenant_leads(db: Session, tenant_id: int,
                  lead_ids: Optional[Sequence[int]] = None) -> List[Lead]:
    query = select(Lead).where(Lead.tenant_id == tenant_id)
    if lead_ids:
        query = query.where(Lead.id.in_(list(lead_ids)))
    return list(db.scalars(query.order_by(Lead.id)).all())


def _get_lead(db: Session, tenant_id: int, lead_id: int) -> Lead:
    lead = db.scalar(select(Lead).where(
        Lead.id == lead_id, Lead.tenant_id == tenant_id))
    if lead is None:
        raise NotFoundError("lead not found for tenant")
    return lead


def _enqueue(db: Session, tenant_id: int, lead_id: int, kind: str,
             item: Dict[str, Any], due_at: datetime,
             idempotency_key: str) -> Tuple[FollowUpTask, bool]:
    existing = db.scalar(select(FollowUpTask).where(
        FollowUpTask.tenant_id == tenant_id,
        FollowUpTask.idempotency_key == idempotency_key))
    if existing is not None:
        return existing, False
    payload = {"kind": kind, "template_key": item.get("template_key"),
               "reason": item.get("reason"), "goal": item.get("goal"),
               "hook": item.get("hook"), "launch_id": item.get("launch_id"),
               "launch_name": item.get("launch_name"),
               "score": item.get("score"),
               "match_reasons": item.get("match_reasons"),
               "approval_status": "pending", "send_mode": "queued_only"}
    task = FollowUpTask(
        tenant_id=tenant_id, lead_id=lead_id,
        title="Presales %s: %s" % (kind, item.get("template_key") or "touch"),
        note=json.dumps(payload), channel=item.get("channel") or "whatsapp",
        status="pending", due_at=due_at, idempotency_key=idempotency_key)
    db.add(task)
    db.flush()
    return task, True


def task_dict(task: FollowUpTask) -> Dict[str, Any]:
    try:
        payload = json.loads(task.note or "{}")
    except (TypeError, ValueError):
        payload = {}
    return {"id": task.id, "lead_id": task.lead_id,
            "kind": payload.get("kind"), "channel": task.channel,
            "template_key": payload.get("template_key"),
            "reason": payload.get("reason"), "goal": payload.get("goal"),
            "hook": payload.get("hook"),
            "launch_id": payload.get("launch_id"),
            "launch_name": payload.get("launch_name"),
            "score": payload.get("score"),
            "match_reasons": payload.get("match_reasons"),
            "approval_status": payload.get("approval_status"),
            "send_mode": payload.get("send_mode", "queued_only"),
            "status": task.status,
            "due_at": task.due_at.isoformat() if task.due_at else None}


def _audit(db: Session, tenant_id: int, action: str, target: str,
           meta: Dict[str, Any]) -> None:
    db.add(AuditEvent(tenant_id=tenant_id, actor="presales_nurturing",
                      action=action, target=target, meta=json.dumps(meta)))


def enqueue_nurturing(db: Session, tenant_id: int, lead_id: int,
                      start_at: Optional[datetime] = None,
                      overrides: Optional[Dict[str, Any]] = None
                      ) -> Dict[str, Any]:
    """Queue the full 90-day cadence for one lead (item 3).

    A stopped lead (visit booked / opted out / lost / won) queues
    nothing and reports the stop reason -- the honest empty state.
    Re-enqueueing the same enrolment date is idempotent per step.
    """
    _ensure_tables(db)
    lead = _get_lead(db, tenant_id, lead_id)
    plan = planner.plan_nurturing(lead_dict(lead, overrides), start_at)
    if plan["status"] != "active":
        return {**plan, "queued": [], "duplicates": 0}
    start_day = plan["started_at"][:10]
    queued, duplicates = [], 0
    for touch in plan["touches"]:
        task, created = _enqueue(
            db, tenant_id, lead_id, "nurture", touch,
            datetime.fromisoformat(touch["due_at"]),
            "presales:nurture:%d:%s:step%d" % (lead_id, start_day, touch["step"]))
        queued.append(task_dict(task))
        duplicates += 0 if created else 1
    _audit(db, tenant_id, "presales.nurture_enqueued", "lead:%d" % lead_id,
           {"touches": len(queued), "duplicates": duplicates})
    db.commit()
    return {**plan, "queued": queued, "duplicates": duplicates}


def enqueue_cold_campaign(db: Session, tenant_id: int, hook: str,
                          fresh_reason: str, channel: str = "whatsapp",
                          lead_ids: Optional[Sequence[int]] = None,
                          preferences: Optional[Dict[int, Dict[str, Any]]] = None,
                          now: Optional[datetime] = None,
                          cold_after_days: int = planner.DEFAULT_COLD_AFTER_DAYS,
                          limit: int = 100) -> Dict[str, Any]:
    """Queue a cold-outreach campaign over this tenant's leads (item 5)."""
    _ensure_tables(db)
    moment = _aware(now) or datetime.now(timezone.utc)
    prefs = preferences or {}
    leads = [lead_dict(row, prefs.get(row.id))
             for row in _tenant_leads(db, tenant_id, lead_ids)]
    try:
        result = planner.build_cold_campaign(
            leads, hook, fresh_reason, channel=channel, now=moment,
            cold_after_days=cold_after_days, limit=limit)
    except ValueError as exc:
        raise ValidationError(str(exc)) from None
    queued, duplicates = [], 0
    for item in result["queue"]:
        task, created = _enqueue(
            db, tenant_id, int(item["lead_id"]), "cold_outreach", item, moment,
            "presales:cold:%s:%s:%d" % (hook, moment.date().isoformat(),
                                        int(item["lead_id"])))
        queued.append(task_dict(task))
        duplicates += 0 if created else 1
    _audit(db, tenant_id, "presales.cold_enqueued", "hook:%s" % hook,
           {"queued": len(queued), "skipped": len(result["skipped"])})
    db.commit()
    return {**result, "queued": queued, "duplicates": duplicates}


def enqueue_recycling(db: Session, tenant_id: int, launch: Dict[str, Any],
                      lead_ids: Optional[Sequence[int]] = None,
                      preferences: Optional[Dict[int, Dict[str, Any]]] = None,
                      now: Optional[datetime] = None,
                      cooldown_days: int = planner.DEFAULT_RECYCLE_COOLDOWN_DAYS,
                      min_score: int = 40, limit: int = 100) -> Dict[str, Any]:
    """Queue lost/no-response leads matched to a new launch (item 6)."""
    _ensure_tables(db)
    moment = _aware(now) or datetime.now(timezone.utc)
    prefs = preferences or {}
    leads = [lead_dict(row, prefs.get(row.id))
             for row in _tenant_leads(db, tenant_id, lead_ids)]
    try:
        result = planner.build_recycling_pool(
            leads, launch, now=moment, cooldown_days=cooldown_days,
            min_score=min_score, limit=limit)
    except ValueError as exc:
        raise ValidationError(str(exc)) from None
    launch_key = launch.get("id") or str(launch.get("name") or "").strip().lower()
    queued, duplicates = [], 0
    for item in result["queue"]:
        task, created = _enqueue(
            db, tenant_id, int(item["lead_id"]), "recycling", item, moment,
            "presales:recycle:%s:%d" % (launch_key, int(item["lead_id"])))
        queued.append(task_dict(task))
        duplicates += 0 if created else 1
    _audit(db, tenant_id, "presales.recycling_enqueued",
           "launch:%s" % launch_key,
           {"queued": len(queued), "skipped": len(result["skipped"])})
    db.commit()
    return {**result, "queued": queued, "duplicates": duplicates}


def list_queue(db: Session, tenant_id: int, kind: Optional[str] = None,
               approval_status: Optional[str] = None,
               limit: int = 100) -> Dict[str, Any]:
    """This tenant's presales queue; empty list is the honest empty state."""
    _ensure_tables(db)
    if kind is not None and kind not in KINDS:
        raise ValidationError("unknown presales kind: %r" % (kind,))
    rows = db.scalars(select(FollowUpTask).where(
        FollowUpTask.tenant_id == tenant_id,
        FollowUpTask.idempotency_key.like("presales:%"))
        .order_by(FollowUpTask.due_at, FollowUpTask.id)).all()
    items = [task_dict(row) for row in rows]
    if kind is not None:
        items = [item for item in items if item["kind"] == kind]
    if approval_status is not None:
        items = [item for item in items
                 if item["approval_status"] == approval_status]
    return {"queue": items[:limit], "total": len(items),
            "empty_reason": None if items else "queue_empty"}


def decide_queue_item(db: Session, tenant_id: int, task_id: int,
                      decision: str) -> Dict[str, Any]:
    """Approve (marker only, still no send) or reject (cancel) one item.

    Approval re-checks the lead's stop conditions: a lead who booked a
    visit, opted out or was lost after queueing cannot be approved --
    the item is cancelled instead and the stop reason is reported.
    """
    _ensure_tables(db)
    if decision not in ("approve", "reject"):
        raise ValidationError("decision must be approve or reject")
    task = db.scalar(select(FollowUpTask).where(
        FollowUpTask.id == task_id, FollowUpTask.tenant_id == tenant_id,
        FollowUpTask.idempotency_key.like("presales:%")))
    if task is None:
        raise NotFoundError("queue item not found for tenant")
    payload = json.loads(task.note or "{}")
    if payload.get("approval_status") != "pending":
        raise ValidationError("queue item already decided")
    if decision == "approve":
        lead = _get_lead(db, tenant_id, task.lead_id)
        # Recycling items exist *because* the lead is lost; every other
        # kind must stop when the lead reaches a stop condition.
        reason = planner.stop_reason(lead_dict(lead))
        if reason is not None and not (
                payload.get("kind") == "recycling" and reason == "lost"):
            payload["approval_status"] = "cancelled"
            payload["cancelled_reason"] = reason
            task.note = json.dumps(payload)
            task.status = "cancelled"
            _audit(db, tenant_id, "presales.queue_cancelled",
                   "task:%d" % task.id, {"stop_reason": reason})
            db.commit()
            return {**task_dict(task), "stop_reason": reason}
        payload["approval_status"] = "approved"
    else:
        payload["approval_status"] = "rejected"
        task.status = "cancelled"
    task.note = json.dumps(payload)
    _audit(db, tenant_id, "presales.queue_%s" % payload["approval_status"],
           "task:%d" % task.id, {"kind": payload.get("kind")})
    db.commit()
    return task_dict(task)
