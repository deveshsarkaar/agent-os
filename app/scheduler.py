"""Automation loop (M-PROD-09): cadence, rescue, no-show, report, CRM sync.

Existing pieces reused, not rebuilt: ``FollowUpTask``/``LeadTouch``
(app.followup), the missed-call draft (app.workflows.missed_call), the
daily-report counts idea (app.reports) and every outbound send through
the M-PROD-08 outreach router (app.connectors.outreach) — so consent,
dry-run-without-creds and send records behave exactly as there.

Automation records live in the existing tenant-scoped ``event_outbox``
table (kind ``automation_record``); a new tenant table would need an RLS
entry outside this fence.  Every function takes an injectable ``now``
(fake clock in tests), is tenant-scoped and idempotent: re-running with
the same inputs returns the existing record/task and sends nothing new.

Deploy wiring: run ``python -m app.scheduler`` from cron/systemd-timer
every few minutes (it ticks all tenants), or call :func:`tick` from a
worker.  ``app/main.py`` is outside this fence, so no in-process timer
is started here; the exact follow-up is one timer/cron entry, or an
``include_router`` + lifespan task if Twin prefers in-process.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .connectors.outreach import OutreachError, OutreachRouter
from .db import Base
from .followup import FollowUpTask, LeadTouch
from .followup.service import create_followup, ensure_task_tables, mark_due
from .leads import Lead
from .models import Approval, AuditEvent, EventOutbox, Tenant, utcnow
from .properties import PropertyListing
from .visits import SiteVisit
from .workflows.missed_call import draft_reply, needs_human

RECORD_KIND = "automation_record"
CADENCE_DAYS = (1, 3, 7, 14)
STOP_STATUSES = ("won", "lost")
DEFAULT_TZ = "Asia/Kolkata"
_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _now(now: Optional[datetime]) -> datetime:
    return _aware(now) if now is not None else utcnow()


def _ensure(db: Session) -> None:
    ensure_task_tables(db)
    Base.metadata.create_all(bind=db.get_bind(), tables=[
        Approval.__table__, PropertyListing.__table__, SiteVisit.__table__])


def _tenant_env(tenant_id: int, base: str) -> str:
    return (os.environ.get("%s_TENANT_%d" % (base, int(tenant_id)), "")
            or os.environ.get(base, "")).strip()


# ------------------------------------------------------------- records
def _find(db: Session, tenant_id: int, key: str) -> Optional[Dict[str, Any]]:
    rows = db.scalars(select(EventOutbox).where(
        EventOutbox.tenant_id == tenant_id,
        EventOutbox.kind == RECORD_KIND).order_by(EventOutbox.id.desc())).all()
    for row in rows:
        try:
            payload = json.loads(row.payload or "{}")
        except ValueError:
            continue
        if payload.get("idempotency_key") == key:
            return {**payload, "record_id": row.id, "duplicate": True}
    return None


def _record(db: Session, tenant_id: int, key: str,
            payload: Dict[str, Any]) -> Dict[str, Any]:
    existing = _find(db, tenant_id, key)
    if existing is not None:
        return existing
    full = {"idempotency_key": key, **payload}
    row = EventOutbox(tenant_id=tenant_id, kind=RECORD_KIND,
                      payload=json.dumps(full, ensure_ascii=False))
    db.add(row)
    db.add(AuditEvent(tenant_id=tenant_id, actor="automation",
                      action="automation." + str(payload.get("automation", "")),
                      target=key[:200],
                      meta=json.dumps({"status": payload.get("status")},
                                      ensure_ascii=False)))
    db.commit()
    db.refresh(row)
    return {**full, "record_id": row.id, "duplicate": False}


def _lead(db: Session, tenant_id: int, lead_id: int) -> Optional[Lead]:
    return db.scalar(select(Lead).where(
        Lead.id == lead_id, Lead.tenant_id == tenant_id))


def record_opt_out(db: Session, tenant_id: int, lead_id: int,
                   now: Optional[datetime] = None) -> Dict[str, Any]:
    """Persist an opt-out; cadence/rescue/no-show stop for this lead."""
    _ensure(db)
    if _lead(db, tenant_id, lead_id) is None:
        raise ValueError("lead not found for tenant")
    return _record(db, tenant_id, "opt-out:%d" % lead_id, {
        "automation": "opt_out", "lead_id": lead_id, "status": "opted_out",
        "at": _now(now).isoformat()})


def _opted_out(db: Session, tenant_id: int, lead_id: int) -> bool:
    return _find(db, tenant_id, "opt-out:%d" % lead_id) is not None


def _stop_reason(db: Session, tenant_id: int, lead: Lead,
                 anchor: Optional[datetime] = None) -> Optional[str]:
    if (lead.status or "new") in STOP_STATUSES:
        return "lead_" + lead.status
    if _opted_out(db, tenant_id, lead.id):
        return "opted_out"
    if anchor is not None:
        touch = db.scalar(select(LeadTouch).where(
            LeadTouch.tenant_id == tenant_id, LeadTouch.lead_id == lead.id))
        if touch is not None and touch.last_reply_at is not None and \
                _aware(touch.last_reply_at) >= anchor:
            return "replied"
    return None


def _send(router: Optional[OutreachRouter], db: Session, tenant_id: int,
          **kwargs: Any) -> Dict[str, Any]:
    try:
        return (router or OutreachRouter()).send(db, tenant_id, **kwargs)
    except OutreachError as exc:
        return {"status": "failed", "error_code": exc.code,
                "error": str(exc), "duplicate": False}


# ------------------------------------------------------------- (a) cadence
def schedule_cadence(db: Session, tenant_id: int, lead_id: int,
                     anchor: datetime, *, opt_in: bool = False,
                     channel: str = "whatsapp") -> Dict[str, Any]:
    """Create day 1/3/7/14 follow-up tasks from ``anchor`` (idempotent)."""
    _ensure(db)
    lead = _lead(db, tenant_id, lead_id)
    if lead is None:
        raise ValueError("lead not found for tenant")
    anchor = _aware(anchor)
    reason = _stop_reason(db, tenant_id, lead, anchor)
    if reason:
        return _record(db, tenant_id,
                       "cadence-stop:%d:%s" % (lead_id, anchor.date()), {
                           "automation": "cadence", "lead_id": lead_id,
                           "status": "stopped", "reason": reason, "tasks": []})
    tasks = []
    for day in CADENCE_DAYS:
        key = "cadence:%d:%s:day%d" % (lead_id, anchor.date().isoformat(), day)
        task, created = create_followup(
            db, tenant_id, lead_id=lead_id,
            due_at=anchor + timedelta(days=day),
            title="Follow-up day %d" % day,
            note=json.dumps({"automation": "cadence", "day": day,
                             "anchor": anchor.isoformat(),
                             "opt_in": bool(opt_in)}),
            channel=channel, idempotency_key=key)
        tasks.append({"task_id": task.id, "day": day,
                      "due_at": _aware(task.due_at).isoformat(),
                      "created": created})
    return {"automation": "cadence", "lead_id": lead_id,
            "status": "scheduled", "tasks": tasks,
            "duplicate": not any(t["created"] for t in tasks)}


def process_cadence(db: Session, tenant_id: int,
                    now: Optional[datetime] = None,
                    router: Optional[OutreachRouter] = None
                    ) -> List[Dict[str, Any]]:
    """Send due cadence touches; stop on reply/won/lost/opt-out."""
    _ensure(db)
    moment = _now(now)
    mark_due(db, tenant_id, moment)
    tasks = db.scalars(select(FollowUpTask).where(
        FollowUpTask.tenant_id == tenant_id,
        FollowUpTask.status.in_(("pending", "due")),
        FollowUpTask.idempotency_key.like("cadence:%"))
        .order_by(FollowUpTask.due_at, FollowUpTask.id)).all()
    results = []
    for task in tasks:
        if _aware(task.due_at) > moment:
            continue
        try:
            meta = json.loads(task.note or "{}")
        except ValueError:
            meta = {}
        lead = _lead(db, tenant_id, task.lead_id)
        if lead is None:
            continue
        anchor = None
        if meta.get("anchor"):
            anchor = _aware(datetime.fromisoformat(meta["anchor"]))
        reason = _stop_reason(db, tenant_id, lead, anchor)
        if reason:
            task.status = "cancelled"
            db.commit()
            results.append(_record(
                db, tenant_id, "cadence-send:%d" % task.id, {
                    "automation": "cadence", "lead_id": lead.id,
                    "task_id": task.id, "day": meta.get("day"),
                    "status": "stopped", "reason": reason}))
            continue
        if not meta.get("opt_in"):
            results.append(_record(
                db, tenant_id, "cadence-send:%d" % task.id, {
                    "automation": "cadence", "lead_id": lead.id,
                    "task_id": task.id, "day": meta.get("day"),
                    "status": "needs_opt_in",
                    "reason": "no recorded opt-in for this lead"}))
            continue
        sent = _send(
            router, db, tenant_id, channel=task.channel or "whatsapp",
            recipient=lead.phone, opt_in=True,
            text=("Namaste %s, aapke liye kuch naye options aaye hain. "
                  "Kya main details bhej doon?" % (lead.name or "ji")),
            subject="Follow-up" if task.channel == "email" else "",
            idempotency_key="cadence-send:%d" % task.id)
        if sent.get("status") in ("sent", "dry_run"):
            task.status = "completed"
            task.completed_at = moment.replace(tzinfo=None)
            db.commit()
        results.append({"automation": "cadence", "lead_id": lead.id,
                        "task_id": task.id, "day": meta.get("day"),
                        "status": sent.get("status"),
                        "error_code": sent.get("error_code"),
                        "duplicate": bool(sent.get("duplicate"))})
    return results


# --------------------------------------------------- (b) missed-call rescue
def missed_call_rescue(db: Session, tenant_id: int, *, call_id: str,
                       phone: str, name: str = "", interest: str = "",
                       opt_in: bool = False, broker: str = "Ghar Leads",
                       slots: Optional[List[str]] = None,
                       now: Optional[datetime] = None,
                       router: Optional[OutreachRouter] = None
                       ) -> Dict[str, Any]:
    """Instant WhatsApp reply for a missed call, once per ``call_id``."""
    _ensure(db)
    key = "missed-call:%s" % str(call_id)[:100]
    existing = _find(db, tenant_id, key)
    if existing is not None:
        return existing
    payload = {"phone": phone, "name": name, "interest": interest,
               "consent": bool(opt_in)}
    if needs_human(payload):
        return _record(db, tenant_id, key, {
            "automation": "missed_call", "call_id": str(call_id),
            "status": "needs_human",
            "reason": "sensitive keywords; human must reply"})
    if not opt_in:
        return _record(db, tenant_id, key, {
            "automation": "missed_call", "call_id": str(call_id),
            "status": "needs_opt_in",
            "reason": "no recorded opt-in for this caller"})
    text = draft_reply(payload, broker=broker, slots=slots)
    sent = _send(router, db, tenant_id, channel="whatsapp",
                 recipient=phone, text=text, opt_in=True,
                 idempotency_key=key)
    return _record(db, tenant_id, key, {
        "automation": "missed_call", "call_id": str(call_id),
        "status": sent.get("status"), "error_code": sent.get("error_code"),
        "at": _now(now).isoformat()})


# ----------------------------------------------------- (c) no-show stopper
def _reschedule_link(tenant_id: int, visit_id: int,
                     base_url: str, now: datetime) -> str:
    exp = int((now + timedelta(days=7)).timestamp())
    body = "%d:%d:%d" % (tenant_id, visit_id, exp)
    sig = hmac.new(settings.jwt_secret.encode(), body.encode(),
                   hashlib.sha256).hexdigest()[:32]
    return ("%s/reschedule?visit=%d&exp=%d&token=%s"
            % (base_url.rstrip("/"), visit_id, exp, sig))


def verify_reschedule_token(tenant_id: int, visit_id: int, exp: int,
                            token: str,
                            now: Optional[datetime] = None) -> bool:
    if int(_now(now).timestamp()) > int(exp):
        return False
    body = "%d:%d:%d" % (tenant_id, visit_id, int(exp))
    expected = hmac.new(settings.jwt_secret.encode(), body.encode(),
                        hashlib.sha256).hexdigest()[:32]
    return hmac.compare_digest(expected, token or "")


def no_show_stopper(db: Session, tenant_id: int, visit_id: int,
                    now: Optional[datetime] = None, *,
                    base_url: str = "", opt_in: bool = False,
                    router: Optional[OutreachRouter] = None
                    ) -> Dict[str, Any]:
    """Reminder in the 24h before a visit; reschedule push after a no-show.

    Phase ``reminder``: slot-24h <= now < slot, visit scheduled.
    Phase ``no_show``: now >= slot+30min, visit scheduled/no_show.
    Each phase fires once per visit.  Without a configured base URL the
    record is ``needs_config`` and nothing is sent (no fake link).
    """
    _ensure(db)
    moment = _now(now)
    visit = db.scalar(select(SiteVisit).where(
        SiteVisit.id == visit_id, SiteVisit.tenant_id == tenant_id))
    if visit is None:
        raise ValueError("visit not found for tenant")
    slot = _aware(visit.slot_at)
    if visit.status == "scheduled" and slot - timedelta(hours=24) <= moment < slot:
        phase = "reminder"
    elif visit.status in ("scheduled", "no_show") and \
            moment >= slot + timedelta(minutes=30):
        phase = "no_show"
    else:
        return {"automation": "no_show", "visit_id": visit_id,
                "status": "not_due", "duplicate": False}
    key = "no-show:%d:%s" % (visit_id, phase)
    existing = _find(db, tenant_id, key)
    if existing is not None:
        return existing
    lead = _lead(db, tenant_id, visit.lead_id)
    if lead is None:
        raise ValueError("lead not found for tenant")
    reason = _stop_reason(db, tenant_id, lead)
    if reason:
        return _record(db, tenant_id, key, {
            "automation": "no_show", "visit_id": visit_id, "phase": phase,
            "status": "stopped", "reason": reason})
    base = (base_url or _tenant_env(tenant_id, "RESCHEDULE_BASE_URL")).strip()
    if not base:
        return _record(db, tenant_id, key, {
            "automation": "no_show", "visit_id": visit_id, "phase": phase,
            "status": "needs_config",
            "reason": "RESCHEDULE_BASE_URL not configured"})
    if not opt_in:
        return _record(db, tenant_id, key, {
            "automation": "no_show", "visit_id": visit_id, "phase": phase,
            "status": "needs_opt_in",
            "reason": "no recorded opt-in for this lead"})
    link = _reschedule_link(tenant_id, visit_id, base, moment)
    if phase == "reminder":
        text = ("Namaste %s, kal aapki site visit hai. Time badalna ho to "
                "yahan se reschedule kar sakte hain: %s"
                % (lead.name or "ji", link))
    else:
        text = ("Namaste %s, aaj visit nahi ho payi, koi baat nahi. "
                "Naya time yahan chun sakte hain: %s"
                % (lead.name or "ji", link))
    sent = _send(router, db, tenant_id, channel="whatsapp",
                 recipient=lead.phone, text=text, opt_in=True,
                 idempotency_key=key)
    return _record(db, tenant_id, key, {
        "automation": "no_show", "visit_id": visit_id, "phase": phase,
        "status": sent.get("status"), "error_code": sent.get("error_code"),
        "reschedule_link": link})


# ------------------------------------------------- (d) daily 8pm owner report
def daily_owner_report(db: Session, tenant_id: int,
                       now: Optional[datetime] = None, *,
                       tz_name: str = "", recipient: str = "",
                       channel: str = "",
                       router: Optional[OutreachRouter] = None
                       ) -> Dict[str, Any]:
    """Once per tenant per local day, at/after 20:00 tenant-local time."""
    _ensure(db)
    moment = _now(now)
    name = tz_name or _tenant_env(tenant_id, "OWNER_REPORT_TZ") or DEFAULT_TZ
    try:
        tz = ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo(DEFAULT_TZ)
        name = DEFAULT_TZ
    local = moment.astimezone(tz)
    if local.time() < time(20, 0):
        return {"automation": "daily_report", "status": "not_due",
                "timezone": name, "duplicate": False}
    day = local.date()
    key = "daily-report:%s" % day.isoformat()
    existing = _find(db, tenant_id, key)
    if existing is not None:
        return existing
    start = datetime.combine(day, time.min, tzinfo=tz).astimezone(timezone.utc)
    end = start + timedelta(days=1)

    def _count(stmt) -> int:
        return len(db.scalars(stmt).all())

    leads_today = _count(select(Lead).where(
        Lead.tenant_id == tenant_id, Lead.created_at >= start,
        Lead.created_at < end))
    visits = db.scalars(select(SiteVisit).where(
        SiteVisit.tenant_id == tenant_id, SiteVisit.slot_at >= start,
        SiteVisit.slot_at < end)).all()
    report = {
        "day": day.isoformat(), "timezone": name,
        "leads_today": leads_today,
        "visits_scheduled": sum(1 for v in visits if v.status == "scheduled"),
        "visits_completed": sum(1 for v in visits if v.status == "completed"),
        "visits_no_show": sum(1 for v in visits if v.status == "no_show"),
        "followups_due": _count(select(FollowUpTask).where(
            FollowUpTask.tenant_id == tenant_id,
            FollowUpTask.status.in_(("pending", "due")),
            FollowUpTask.due_at < end)),
        "approvals_waiting": _count(select(Approval).where(
            Approval.tenant_id == tenant_id, Approval.status == "pending")),
        "median_first_reply_seconds": None,
    }
    text = ("Daily Report %s\nAaj ke leads: %d\nVisits complete: %d, "
            "no-show: %d\nFollow-up due: %d\nApproval waiting: %d"
            % (day.isoformat(), report["leads_today"],
               report["visits_completed"], report["visits_no_show"],
               report["followups_due"], report["approvals_waiting"]))
    to = recipient or _tenant_env(tenant_id, "OWNER_REPORT_RECIPIENT")
    via = (channel or _tenant_env(tenant_id, "OWNER_REPORT_CHANNEL")
           or "whatsapp").lower()
    if not to:
        return _record(db, tenant_id, key, {
            "automation": "daily_report", "status": "dry_run",
            "reason": "OWNER_REPORT_RECIPIENT not configured",
            "report": report})
    sent = _send(router, db, tenant_id, channel=via, recipient=to,
                 text=text, subject="Daily Report %s" % day.isoformat(),
                 opt_in=True, idempotency_key=key)
    return _record(db, tenant_id, key, {
        "automation": "daily_report", "status": sent.get("status"),
        "error_code": sent.get("error_code"), "channel": via,
        "report": report})


# ------------------------------------------- (e) CRM sync + duplicate leads
def _norm_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    return digits[-10:] if len(digits) >= 10 else digits


def _lead_email(lead: Lead) -> str:
    match = _EMAIL_RE.search(" ".join(
        [lead.name or "", lead.source or "", lead.message or ""]))
    return match.group(0).lower() if match else ""


def crm_sync(db: Session, tenant_id: int,
             now: Optional[datetime] = None) -> Dict[str, Any]:
    """Flag duplicate leads (same normalized phone/email), never delete.

    Primary = oldest lead in a duplicate group; later leads get a
    ``duplicate_of`` sync record + audit trail.  Re-sync is idempotent.
    """
    _ensure(db)
    leads = db.scalars(select(Lead).where(Lead.tenant_id == tenant_id)
                       .order_by(Lead.id)).all()
    primary: Dict[str, int] = {}
    synced = duplicates = 0
    for lead in leads:
        keys = []
        if _norm_phone(lead.phone):
            keys.append("phone:" + _norm_phone(lead.phone))
        if _lead_email(lead):
            keys.append("email:" + _lead_email(lead))
        dup_of = next((primary[k] for k in keys if k in primary), None)
        for k in keys:
            primary.setdefault(k, lead.id)
        digest = hashlib.sha256(
            "|".join(keys).encode()).hexdigest()[:16]
        record = _record(db, tenant_id,
                         "crm-sync:%d:%s" % (lead.id, digest), {
                             "automation": "crm_sync", "lead_id": lead.id,
                             "status": "duplicate_flagged" if dup_of
                             else "synced",
                             "duplicate_of": dup_of,
                             "at": _now(now).isoformat()})
        if record.get("duplicate"):
            continue
        if dup_of:
            duplicates += 1
        else:
            synced += 1
    return {"automation": "crm_sync", "tenant_id": tenant_id,
            "leads": len(leads), "synced": synced,
            "duplicates_flagged": duplicates}


# ------------------------------------------------------------------- tick
def tick(db: Session, now: Optional[datetime] = None,
         tenant_id: Optional[int] = None,
         router: Optional[OutreachRouter] = None) -> Dict[str, Any]:
    """One scheduler pass; safe to run every few minutes from cron."""
    _ensure(db)
    moment = _now(now)
    if tenant_id is not None:
        tenant_ids = [tenant_id]
    else:
        tenant_ids = [t.id for t in db.scalars(select(Tenant)).all()]
    summary: Dict[str, Any] = {"at": moment.isoformat(), "tenants": {}}
    for tid in tenant_ids:
        visits = db.scalars(select(SiteVisit).where(
            SiteVisit.tenant_id == tid,
            SiteVisit.status.in_(("scheduled", "no_show")))).all()
        summary["tenants"][str(tid)] = {
            "cadence": process_cadence(db, tid, moment, router),
            "no_show": [no_show_stopper(db, tid, v.id, moment, router=router)
                        for v in visits],
            "daily_report": daily_owner_report(db, tid, moment,
                                               router=router),
            "crm_sync": crm_sync(db, tid, moment),
        }
    return summary


def main() -> int:  # pragma: no cover - deploy entrypoint
    import argparse

    from .db import SessionLocal

    parser = argparse.ArgumentParser(description="Automation loop tick")
    parser.add_argument("--tenant-id", type=int, default=None)
    args = parser.parse_args()
    db = SessionLocal()
    try:
        print(json.dumps(tick(db, tenant_id=args.tenant_id),
                         ensure_ascii=False, default=str))
    finally:
        db.close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
