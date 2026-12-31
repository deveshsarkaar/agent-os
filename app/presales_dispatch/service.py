"""24x7 presales scheduler tick: queue, defer, digest -- never send.

One tenant-scoped, idempotent pass (safe from cron every few minutes,
including overnight) that:

1. builds the lead-reply queue (a reply newer than our last outbound
   becomes one approval-gated follow-up task),
2. queues visit reminders for site visits inside the next 24h,
3. dispatch-plans every due follow-up task, re-checking stop
   conditions (visit booked / opt-out / won / lost / max attempts) at
   dispatch-plan time -- stopped items are cancelled, items outside
   the call daytime window or message quiet hours are deferred to the
   next allowed instant in the region timezone,
4. generates the owner daily digest once per local day and *queues*
   it (event_outbox ``owner_digest_queued``) -- it is never sent here,
   and an empty day produces an honest empty digest, and
5. writes a run log (event_outbox ``scheduler_run_log``).

Re-running the same tick instant returns the existing run log and
changes nothing. Queued work reuses the existing tenant tables
``follow_up_tasks`` / ``event_outbox``, so no new tenant table and no
RLS-registry (app.db / postgres_rls) change is needed. Nothing here
sends a WhatsApp/email or places a call.
"""
from __future__ import annotations

import json
from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import Base
from ..followup import FollowUpTask, LeadTouch
from ..leads import Lead
from ..models import AuditEvent, EventOutbox, Tenant
from ..presales_nurturing import planner
from ..presales_nurturing.service import lead_dict, task_dict
from .dispatch import build_dispatch_plan, dispatch_stop_reason
from .windows import WindowConfig, config_from_env, next_allowed_at

RUN_LOG_KIND = "scheduler_run_log"
DIGEST_KIND = "owner_digest_queued"


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(
        tzinfo=timezone.utc)


def _ensure_tables(db: Session) -> None:
    from ..properties import PropertyListing
    from ..visits import SiteVisit

    Base.metadata.create_all(bind=db.get_bind(), tables=[
        Tenant.__table__, Lead.__table__, PropertyListing.__table__,
        SiteVisit.__table__, LeadTouch.__table__,
        FollowUpTask.__table__, AuditEvent.__table__,
        EventOutbox.__table__])


def _payload(task: FollowUpTask) -> Dict[str, Any]:
    try:
        data = json.loads(task.note or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _outbox_find(db: Session, tenant_id: int, kind: str,
                 key: str) -> Optional[Dict[str, Any]]:
    rows = db.scalars(select(EventOutbox).where(
        EventOutbox.tenant_id == tenant_id,
        EventOutbox.kind == kind).order_by(EventOutbox.id.desc())).all()
    for row in rows:
        try:
            payload = json.loads(row.payload or "{}")
        except ValueError:
            continue
        if payload.get("idempotency_key") == key:
            return {**payload, "record_id": row.id, "duplicate": True}
    return None


def _outbox_add(db: Session, tenant_id: int, kind: str, key: str,
                payload: Dict[str, Any]) -> Dict[str, Any]:
    existing = _outbox_find(db, tenant_id, kind, key)
    if existing is not None:
        return existing
    full = {"idempotency_key": key, **payload}
    row = EventOutbox(tenant_id=tenant_id, kind=kind,
                      payload=json.dumps(full, ensure_ascii=False))
    db.add(row)
    db.commit()
    db.refresh(row)
    return {**full, "record_id": row.id, "duplicate": False}


def _opted_out_lead_ids(db: Session, tenant_id: int) -> set:
    """Opt-outs recorded by app.scheduler.record_opt_out."""
    ids = set()
    rows = db.scalars(select(EventOutbox).where(
        EventOutbox.tenant_id == tenant_id,
        EventOutbox.kind == "automation_record")).all()
    for row in rows:
        try:
            payload = json.loads(row.payload or "{}")
        except ValueError:
            continue
        key = str(payload.get("idempotency_key") or "")
        if key.startswith("opt-out:"):
            try:
                ids.add(int(key.split(":", 1)[1]))
            except ValueError:
                continue
    return ids


def _lead_states(db: Session, tenant_id: int, moment: datetime,
                 preferences: Optional[Dict[int, Dict[str, Any]]]
                 ) -> Dict[int, Dict[str, Any]]:
    from ..visits import SiteVisit

    opted_out = _opted_out_lead_ids(db, tenant_id)
    booked = {v.lead_id for v in db.scalars(select(SiteVisit).where(
        SiteVisit.tenant_id == tenant_id,
        SiteVisit.status == "scheduled")).all()
        if _aware(v.slot_at) is not None and _aware(v.slot_at) >= moment}
    states: Dict[int, Dict[str, Any]] = {}
    for lead in db.scalars(select(Lead).where(
            Lead.tenant_id == tenant_id)).all():
        state = lead_dict(lead, (preferences or {}).get(lead.id))
        if lead.id in opted_out:
            state["opted_out"] = True
        if lead.id in booked:
            state["visit_booked"] = True
        states[lead.id] = state
    return states


def _attempts_by_lead(db: Session, tenant_id: int) -> Dict[int, int]:
    attempts: Dict[int, int] = {}
    for task in db.scalars(select(FollowUpTask).where(
            FollowUpTask.tenant_id == tenant_id,
            FollowUpTask.status == "completed")).all():
        attempts[task.lead_id] = attempts.get(task.lead_id, 0) + 1
    return attempts


def _queue_task(db: Session, tenant_id: int, lead_id: int, kind: str,
                channel: str, template_key: str, reason: str,
                due_at: datetime, idempotency_key: str
                ) -> tuple:
    existing = db.scalar(select(FollowUpTask).where(
        FollowUpTask.tenant_id == tenant_id,
        FollowUpTask.idempotency_key == idempotency_key))
    if existing is not None:
        return existing, False
    task = FollowUpTask(
        tenant_id=tenant_id, lead_id=lead_id,
        title="Presales %s: %s" % (kind, template_key),
        note=json.dumps({"kind": kind, "template_key": template_key,
                         "reason": reason, "goal": "visit_booked",
                         "approval_status": "pending",
                         "send_mode": "queued_only"}),
        channel=channel, status="pending", due_at=due_at,
        idempotency_key=idempotency_key)
    db.add(task)
    db.flush()
    return task, True


def queue_lead_replies(db: Session, tenant_id: int, moment: datetime,
                       states: Dict[int, Dict[str, Any]],
                       cfg: WindowConfig) -> List[Dict[str, Any]]:
    """One queued, approval-gated task per unanswered lead reply."""
    queued = []
    touches = db.scalars(select(LeadTouch).where(
        LeadTouch.tenant_id == tenant_id,
        LeadTouch.last_reply_at.is_not(None))).all()
    for touch in touches:
        reply_at = _aware(touch.last_reply_at)
        outbound_at = _aware(touch.last_outbound_at)
        if reply_at is None or (outbound_at is not None
                                and reply_at <= outbound_at):
            continue
        state = states.get(touch.lead_id)
        if state is None:
            continue
        if dispatch_stop_reason({"kind": "lead_reply"}, state):
            queued.append({"lead_id": touch.lead_id, "status": "stopped",
                           "stop_reason": dispatch_stop_reason(
                               {"kind": "lead_reply"}, state)})
            continue
        due = next_allowed_at("whatsapp", moment, cfg)
        task, created = _queue_task(
            db, tenant_id, touch.lead_id, "lead_reply", "whatsapp",
            "reply_follow_up", "lead replied; answer before nurturing",
            due, "presales:reply:%d:%d" % (
                touch.lead_id, int(reply_at.timestamp())))
        queued.append({**task_dict(task), "created": created})
    db.commit()
    return queued


def queue_visit_reminders(db: Session, tenant_id: int, moment: datetime,
                          states: Dict[int, Dict[str, Any]],
                          cfg: WindowConfig) -> List[Dict[str, Any]]:
    """Queue (never send) a reminder for visits in the next 24 hours."""
    from ..visits import SiteVisit

    queued = []
    visits = db.scalars(select(SiteVisit).where(
        SiteVisit.tenant_id == tenant_id,
        SiteVisit.status == "scheduled")).all()
    for visit in visits:
        slot = _aware(visit.slot_at)
        if slot is None or not moment < slot <= moment + timedelta(hours=24):
            continue
        state = states.get(visit.lead_id)
        if state is None:
            continue
        reason = dispatch_stop_reason({"kind": "visit_reminder"}, state)
        if reason:
            queued.append({"visit_id": visit.id, "lead_id": visit.lead_id,
                           "status": "stopped", "stop_reason": reason})
            continue
        due = next_allowed_at("whatsapp", moment, cfg)
        if due >= slot:
            queued.append({"visit_id": visit.id, "lead_id": visit.lead_id,
                           "status": "deferred_past_visit",
                           "defer_reason": "quiet_hours",
                           "scheduled_at": due.isoformat(),
                           "visit_at": slot.isoformat()})
            continue
        task, created = _queue_task(
            db, tenant_id, visit.lead_id, "visit_reminder", "whatsapp",
            "visit_reminder_24h", "site visit inside the next 24 hours",
            due, "presales:reminder:%d" % visit.id)
        queued.append({**task_dict(task), "visit_id": visit.id,
                       "created": created})
    db.commit()
    return queued


def build_owner_digest(db: Session, tenant_id: int, moment: datetime,
                       cfg: WindowConfig) -> Dict[str, Any]:
    """Generate + queue today's owner digest once; never send it.

    Before ``digest_hour`` local time it is honestly ``not_due``; a day
    with no activity queues an honest empty digest, not fake numbers.
    """
    local = moment.astimezone(cfg.tz)
    if local.time() < time(cfg.digest_hour, 0):
        return {"status": "not_due", "timezone": cfg.effective_tz_name,
                "digest_hour": cfg.digest_hour, "duplicate": False,
                "send_mode": "queued_only"}
    day = local.date()
    key = "owner-digest:%s" % day.isoformat()
    existing = _outbox_find(db, tenant_id, DIGEST_KIND, key)
    if existing is not None:
        return existing
    from ..visits import SiteVisit

    start = datetime.combine(day, time.min, tzinfo=cfg.tz).astimezone(
        timezone.utc)
    end = start + timedelta(days=1)

    def _count(stmt) -> int:
        return len(db.scalars(stmt).all())

    visits = db.scalars(select(SiteVisit).where(
        SiteVisit.tenant_id == tenant_id, SiteVisit.slot_at >= start,
        SiteVisit.slot_at < end)).all()
    tasks = db.scalars(select(FollowUpTask).where(
        FollowUpTask.tenant_id == tenant_id,
        FollowUpTask.status.in_(("pending", "due")))).all()
    counts = {
        "leads_today": _count(select(Lead).where(
            Lead.tenant_id == tenant_id, Lead.created_at >= start,
            Lead.created_at < end)),
        "replies_waiting": sum(
            1 for t in tasks if _payload(t).get("kind") == "lead_reply"),
        "followups_due": sum(
            1 for t in tasks
            if _aware(t.due_at) is not None and _aware(t.due_at) < end),
        "approvals_waiting": sum(
            1 for t in tasks
            if _payload(t).get("approval_status") == "pending"),
        "visits_scheduled": sum(1 for v in visits
                                if v.status == "scheduled"),
        "visits_completed": sum(1 for v in visits
                                if v.status == "completed"),
        "visits_no_show": sum(1 for v in visits if v.status == "no_show"),
    }
    empty = not any(counts.values())
    text = ("Daily digest %s: no activity today." % day.isoformat()
            if empty else
            "Daily digest %s\nLeads today: %d\nReplies waiting: %d\n"
            "Follow-ups due: %d\nApprovals waiting: %d\n"
            "Visits scheduled/completed/no-show: %d/%d/%d" % (
                day.isoformat(), counts["leads_today"],
                counts["replies_waiting"], counts["followups_due"],
                counts["approvals_waiting"], counts["visits_scheduled"],
                counts["visits_completed"], counts["visits_no_show"]))
    return _outbox_add(db, tenant_id, DIGEST_KIND, key, {
        "status": "queued", "day": day.isoformat(),
        "timezone": cfg.effective_tz_name, "counts": counts,
        "text": text, "empty": empty,
        "empty_reason": "no_activity_today" if empty else None,
        "send_mode": "queued_only", "sent": False})


def run_tick(db: Session, tenant_id: int,
             now: Optional[datetime] = None,
             config: Optional[WindowConfig] = None,
             max_attempts: int = planner.DEFAULT_MAX_ATTEMPTS,
             preferences: Optional[Dict[int, Dict[str, Any]]] = None
             ) -> Dict[str, Any]:
    """One 24x7 scheduler pass for one tenant. Idempotent per instant."""
    _ensure_tables(db)
    cfg = config_from_env(config)
    moment = _aware(now) or datetime.now(timezone.utc)
    run_key = "tick:%s" % moment.isoformat()
    existing = _outbox_find(db, tenant_id, RUN_LOG_KIND, run_key)
    if existing is not None:
        return existing
    states = _lead_states(db, tenant_id, moment, preferences)
    replies = queue_lead_replies(db, tenant_id, moment, states, cfg)
    reminders = queue_visit_reminders(db, tenant_id, moment, states, cfg)

    due_tasks = [t for t in db.scalars(select(FollowUpTask).where(
        FollowUpTask.tenant_id == tenant_id,
        FollowUpTask.status.in_(("pending", "due")))
        .order_by(FollowUpTask.due_at, FollowUpTask.id)).all()
        if _aware(t.due_at) is not None and _aware(t.due_at) <= moment]
    items = []
    for task in due_tasks:
        payload = _payload(task)
        items.append({"id": task.id, "lead_id": task.lead_id,
                      "kind": payload.get("kind"),
                      "channel": task.channel,
                      "template_key": payload.get("template_key"),
                      "approval_status": payload.get(
                          "approval_status", "approved"),
                      "due_at": _aware(task.due_at)})
    plan = build_dispatch_plan(items, states, now=moment, config=cfg,
                               attempts_by_lead=_attempts_by_lead(
                                   db, tenant_id),
                               max_attempts=max_attempts)
    by_id = {t.id: t for t in due_tasks}
    for entry in plan["items"]:
        task = by_id[entry["task_id"]]
        if entry["status"] == "stopped":
            payload = _payload(task)
            payload.update(approval_status="cancelled",
                           cancelled_reason=entry["stop_reason"])
            task.note = json.dumps(payload)
            task.status = "cancelled"
        elif entry["status"] == "deferred":
            task.due_at = datetime.fromisoformat(entry["scheduled_at"])
            task.status = "pending"
    db.add(AuditEvent(
        tenant_id=tenant_id, actor="presales_scheduler",
        action="presales.scheduler_tick", target=run_key[:200],
        meta=json.dumps({"counts": plan["counts"]}, ensure_ascii=False)))
    db.commit()
    digest = build_owner_digest(db, tenant_id, moment, cfg)
    summary = {"status": "completed", "tenant_id": tenant_id,
               "at": moment.isoformat(), "window": cfg.describe(),
               "lead_replies": replies, "visit_reminders": reminders,
               "dispatch": plan, "owner_digest": digest,
               "send_mode": "queued_only", "sent": False}
    return _outbox_add(db, tenant_id, RUN_LOG_KIND, run_key, summary)


def list_run_log(db: Session, tenant_id: int,
                 limit: int = 20) -> Dict[str, Any]:
    _ensure_tables(db)
    rows = db.scalars(select(EventOutbox).where(
        EventOutbox.tenant_id == tenant_id,
        EventOutbox.kind == RUN_LOG_KIND)
        .order_by(EventOutbox.id.desc())).all()
    runs = []
    for row in rows[:limit]:
        try:
            runs.append({**json.loads(row.payload or "{}"),
                         "record_id": row.id})
        except ValueError:
            continue
    return {"runs": runs, "total": len(rows),
            "empty_reason": None if runs else "no_runs_yet"}


def latest_digest(db: Session, tenant_id: int) -> Dict[str, Any]:
    _ensure_tables(db)
    row = db.scalar(select(EventOutbox).where(
        EventOutbox.tenant_id == tenant_id,
        EventOutbox.kind == DIGEST_KIND)
        .order_by(EventOutbox.id.desc()))
    if row is None:
        return {"status": "none", "empty_reason": "no_digest_queued",
                "send_mode": "queued_only", "sent": False}
    return {**json.loads(row.payload or "{}"), "record_id": row.id}
