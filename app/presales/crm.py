"""Internal CRM write-back: record every call, chat and outcome (item 8).

Flow (graph-interface pattern, no LangGraph -- it is not a declared
dependency): ``record_activity`` validates the tenant boundary, writes
the activity + audit event + event-outbox row, then enqueues one
``crm_outbox`` row for external write-back.  ``drain_outbox`` is the
only path that could talk to an external CRM, and only through an
injected provider object; with no provider it reports the honest
``not_connected`` state and sends nothing.  Retries use exponential
backoff and the same idempotency key on every attempt, so a provider
that honours idempotency keys can never double-write.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Protocol, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import Base, engine
from ..leads import Lead
from ..models import Agent, AuditEvent, EventOutbox, Tenant, utcnow
from . import ACTIVITY_KINDS, CrmActivity, CrmOutboxEntry

MAX_ATTEMPTS = 5
MAX_LIMIT = 200


class CrmError(Exception):
    """Base for CRM write-back errors."""


class NotFoundError(CrmError):
    """Lead/agent/activity missing or belonging to another tenant (-> 404)."""


class ValidationError(CrmError):
    """Bad kind / field value (-> 422)."""


class CrmProvider(Protocol):
    """External CRM adapter interface (implemented outside this package).

    ``push`` receives the activity dict plus its idempotency key and
    returns the provider-side id.  Raising means "retry later".
    """

    name: str

    def push(self, activity: Dict[str, Any], idempotency_key: str) -> str:
        ...


def ensure_tables(bind: Any = None) -> None:
    Base.metadata.create_all(
        bind=bind if bind is not None else engine,
        tables=[Tenant.__table__, Lead.__table__, Agent.__table__,
                CrmActivity.__table__, CrmOutboxEntry.__table__,
                AuditEvent.__table__, EventOutbox.__table__])


def _as_utc(value: Optional[datetime]) -> datetime:
    if value is None:
        return utcnow()
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def activity_dict(activity: CrmActivity,
                  outbox: Optional[CrmOutboxEntry] = None) -> Dict[str, Any]:
    try:
        payload = json.loads(activity.payload or "{}")
    except (TypeError, ValueError):
        payload = {}
    return {
        "id": activity.id,
        "tenant_id": activity.tenant_id,
        "lead_id": activity.lead_id,
        "agent_id": activity.agent_id,
        "kind": activity.kind,
        "channel": activity.channel,
        "direction": activity.direction,
        "outcome": activity.outcome,
        "summary": activity.summary,
        "payload": payload,
        "idempotency_key": activity.idempotency_key,
        "occurred_at": activity.occurred_at.isoformat()
        if activity.occurred_at else None,
        "crm_sync_status": outbox.status if outbox is not None else None,
        "crm_external_id": outbox.external_id if outbox is not None else None,
    }


def outbox_dict(entry: CrmOutboxEntry) -> Dict[str, Any]:
    return {
        "id": entry.id,
        "tenant_id": entry.tenant_id,
        "activity_id": entry.activity_id,
        "provider": entry.provider,
        "status": entry.status,
        "attempts": entry.attempts,
        "next_attempt_at": entry.next_attempt_at.isoformat()
        if entry.next_attempt_at else None,
        "external_id": entry.external_id,
        "last_error": entry.last_error,
        "idempotency_key": entry.idempotency_key,
    }


def _tenant_row(db: Session, model: Any, row_id: int, tenant_id: int,
                label: str) -> Any:
    row = db.scalar(select(model).where(
        model.id == row_id, model.tenant_id == tenant_id))
    if row is None:
        raise NotFoundError("%s not found" % label)
    return row


def record_activity(
    db: Session,
    tenant_id: int,
    kind: str,
    idempotency_key: str,
    lead_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    channel: str = "",
    direction: str = "",
    outcome: str = "",
    summary: str = "",
    payload: Optional[Dict[str, Any]] = None,
    occurred_at: Optional[datetime] = None,
    provider_name: str = "",
) -> Tuple[CrmActivity, CrmOutboxEntry, bool]:
    """Write one activity to the internal CRM and queue external write-back.

    Returns ``(activity, outbox_entry, created)``.  A replay with the
    same ``(tenant_id, idempotency_key)`` returns the original rows with
    ``created=False`` and writes nothing new.  Caller commits.
    """
    if kind not in ACTIVITY_KINDS:
        raise ValidationError("unknown activity kind: %r" % (kind,))
    if not idempotency_key:
        raise ValidationError("idempotency_key is required")
    ensure_tables(db.get_bind())
    existing = db.scalar(select(CrmActivity).where(
        CrmActivity.tenant_id == tenant_id,
        CrmActivity.idempotency_key == idempotency_key))
    if existing is not None:
        entry = db.scalar(select(CrmOutboxEntry).where(
            CrmOutboxEntry.tenant_id == tenant_id,
            CrmOutboxEntry.activity_id == existing.id))
        return existing, entry, False
    if lead_id is not None:
        _tenant_row(db, Lead, lead_id, tenant_id, "lead")
    if agent_id is not None:
        _tenant_row(db, Agent, agent_id, tenant_id, "agent")
    activity = CrmActivity(
        tenant_id=tenant_id, lead_id=lead_id, agent_id=agent_id, kind=kind,
        channel=channel or "", direction=direction or "",
        outcome=outcome or "", summary=summary or "",
        payload=json.dumps(payload or {}),
        idempotency_key=idempotency_key,
        occurred_at=_as_utc(occurred_at))
    db.add(activity)
    db.flush()
    # No provider configured -> honest not_connected, never a fake "queued
    # to HubSpot" claim.  A named provider queues for drain_outbox.
    entry = CrmOutboxEntry(
        tenant_id=tenant_id, activity_id=activity.id,
        provider=provider_name or "",
        status="queued" if provider_name else "not_connected",
        payload=json.dumps(activity_dict(activity)),
        idempotency_key=idempotency_key)
    db.add(entry)
    db.add(AuditEvent(
        tenant_id=tenant_id, actor="presales-crm",
        action="crm_activity", target="lead:%s" % lead_id,
        meta=json.dumps({"kind": kind, "activity_id": activity.id,
                         "outcome": outcome or ""})))
    db.add(EventOutbox(
        tenant_id=tenant_id, kind="crm_activity",
        payload=json.dumps({"activity_id": activity.id, "kind": kind,
                            "lead_id": lead_id, "agent_id": agent_id})))
    db.flush()
    return activity, entry, True


def record_call(db: Session, tenant_id: int, idempotency_key: str,
                **kwargs: Any) -> Tuple[CrmActivity, CrmOutboxEntry, bool]:
    return record_activity(db, tenant_id, "call", idempotency_key, **kwargs)


def record_chat(db: Session, tenant_id: int, idempotency_key: str,
                **kwargs: Any) -> Tuple[CrmActivity, CrmOutboxEntry, bool]:
    return record_activity(db, tenant_id, "chat", idempotency_key, **kwargs)


def record_outcome(db: Session, tenant_id: int, idempotency_key: str,
                   outcome: str, **kwargs: Any,
                   ) -> Tuple[CrmActivity, CrmOutboxEntry, bool]:
    if not outcome:
        raise ValidationError("outcome is required")
    return record_activity(db, tenant_id, "outcome", idempotency_key,
                           outcome=outcome, **kwargs)


def list_activities(db: Session, tenant_id: int,
                    lead_id: Optional[int] = None,
                    kind: Optional[str] = None,
                    limit: int = 50, offset: int = 0,
                    ) -> Tuple[list, int]:
    ensure_tables(db.get_bind())
    stmt = select(CrmActivity).where(CrmActivity.tenant_id == tenant_id)
    if lead_id is not None:
        stmt = stmt.where(CrmActivity.lead_id == lead_id)
    if kind is not None:
        if kind not in ACTIVITY_KINDS:
            raise ValidationError("unknown activity kind: %r" % (kind,))
        stmt = stmt.where(CrmActivity.kind == kind)
    rows = db.scalars(stmt.order_by(
        CrmActivity.occurred_at.desc(), CrmActivity.id.desc())).all()
    total = len(rows)
    limit = max(1, min(int(limit), MAX_LIMIT))
    page = rows[max(0, int(offset)):max(0, int(offset)) + limit]
    out = []
    for activity in page:
        entry = db.scalar(select(CrmOutboxEntry).where(
            CrmOutboxEntry.tenant_id == tenant_id,
            CrmOutboxEntry.activity_id == activity.id))
        out.append(activity_dict(activity, entry))
    return out, total


def sync_status(db: Session, tenant_id: int) -> Dict[str, Any]:
    """Outbox counts; ``connected`` is False until a provider is named."""
    ensure_tables(db.get_bind())
    counts = {status: 0 for status in
              ("queued", "not_connected", "sent", "failed", "dead")}
    providers = set()
    for entry in db.scalars(select(CrmOutboxEntry).where(
            CrmOutboxEntry.tenant_id == tenant_id)).all():
        if entry.status in counts:
            counts[entry.status] += 1
        if entry.provider:
            providers.add(entry.provider)
    return {"connected": bool(providers),
            "providers": sorted(providers), "counts": counts}


def drain_outbox(db: Session, tenant_id: int,
                 provider: Optional[CrmProvider] = None,
                 limit: int = 50,
                 now: Optional[datetime] = None) -> Dict[str, Any]:
    """Attempt queued/failed write-backs through an injected provider.

    With ``provider=None`` nothing is sent and the result says so.
    Caller commits.
    """
    ensure_tables(db.get_bind())
    if provider is None:
        status = sync_status(db, tenant_id)
        return {"connected": False, "sent": 0, "failed": 0, "dead": 0,
                "skipped": status["counts"]["not_connected"]
                + status["counts"]["queued"],
                "detail": "no CRM provider connected; activities are "
                          "stored internally and queued, nothing sent"}
    moment = _as_utc(now)
    naive = moment.replace(tzinfo=None)
    entries = db.scalars(select(CrmOutboxEntry).where(
        CrmOutboxEntry.tenant_id == tenant_id,
        CrmOutboxEntry.status.in_(("queued", "failed", "not_connected")),
    ).order_by(CrmOutboxEntry.id).limit(max(1, min(int(limit), MAX_LIMIT)))
    ).all()
    sent = failed = dead = skipped = 0
    for entry in entries:
        due = entry.next_attempt_at
        if due is not None and due.replace(tzinfo=None) > naive:
            skipped += 1
            continue
        activity = db.scalar(select(CrmActivity).where(
            CrmActivity.id == entry.activity_id,
            CrmActivity.tenant_id == tenant_id))
        if activity is None:
            entry.status = "dead"
            entry.last_error = "activity missing"
            dead += 1
            continue
        entry.provider = getattr(provider, "name", "") or entry.provider
        entry.attempts += 1
        try:
            external_id = provider.push(
                activity_dict(activity, entry), entry.idempotency_key)
        except Exception as exc:  # noqa: BLE001 - provider boundary
            entry.last_error = str(exc)[:500]
            if entry.attempts >= MAX_ATTEMPTS:
                entry.status = "dead"
                entry.next_attempt_at = None
                dead += 1
            else:
                entry.status = "failed"
                entry.next_attempt_at = moment + timedelta(
                    minutes=2 ** entry.attempts)
                failed += 1
            continue
        entry.status = "sent"
        entry.external_id = str(external_id or "")
        entry.last_error = ""
        entry.next_attempt_at = None
        sent += 1
    db.flush()
    return {"connected": True, "sent": sent, "failed": failed,
            "dead": dead, "skipped": skipped, "detail": "drain complete"}
