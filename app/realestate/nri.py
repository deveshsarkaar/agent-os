"""NRI desk: timezone-aware reply windows, quiet hours and a scheduled
reply queue.  Queue/generation only -- nothing is sent from here; a
sender consumes due replies and marks them ready/done downstream."""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..integrations.adapters._portals import normalize_phone
from . import REPLY_STATUSES, ScheduledReply
from .common import (
    ValidationError, clean, emit, ensure_schema, get_row, iso, opt_text,
    page, parse_datetime,
)

IST = ZoneInfo("Asia/Kolkata")


def _zone(name: Any) -> ZoneInfo:
    text = clean(name, 60)
    if not text:
        raise ValidationError("timezone is required (IANA name)")
    try:
        return ZoneInfo(text)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValidationError("unknown timezone: %s" % text) from None


def _hour(fields: Dict[str, Any], key: str, default: int) -> int:
    value = fields.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) \
            or not 0 <= value <= 23:
        raise ValidationError("%s must be an hour 0-23" % key)
    return value


def _in_quiet(local: datetime, quiet_start: int, quiet_end: int) -> bool:
    if quiet_start == quiet_end:
        return False  # quiet hours disabled
    hour = local.hour
    if quiet_start < quiet_end:
        return quiet_start <= hour < quiet_end
    return hour >= quiet_start or hour < quiet_end  # wraps midnight


def _allowed(local: datetime, window_start: int, window_end: int,
             quiet_start: int, quiet_end: int) -> bool:
    return window_start <= local.hour < window_end and \
        not _in_quiet(local, quiet_start, quiet_end)


def next_reply_time(now_utc: datetime, tz_name: str, *,
                    window_start_hour: int = 9, window_end_hour: int = 21,
                    quiet_start_hour: int = 21,
                    quiet_end_hour: int = 8) -> datetime:
    """Earliest instant >= ``now_utc`` inside the contact's local reply
    window and outside their quiet hours.

    The window is same-day local time [start, end); quiet hours may
    wrap midnight (default 21:00-08:00) and shrink the window further.
    Boundaries are constructed in local time via zoneinfo, so DST
    transitions are honoured.  Raises if window and quiet hours leave
    no allowed hour at all.
    """
    if not 0 <= window_start_hour < window_end_hour <= 24:
        raise ValidationError("reply window must satisfy start < end")
    zone = _zone(tz_name)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    now_utc = now_utc.astimezone(timezone.utc)
    if not any(_allowed(datetime(2026, 1, 1, hour, tzinfo=zone),
                        window_start_hour, window_end_hour,
                        quiet_start_hour, quiet_end_hour)
               for hour in range(24)):
        raise ValidationError(
            "quiet hours cover the whole reply window; nothing can be sent")
    candidate = now_utc
    for _ in range(8):
        local = candidate.astimezone(zone)
        if _allowed(local, window_start_hour, window_end_hour,
                    quiet_start_hour, quiet_end_hour):
            return candidate
        # Jump to the next local boundary that could open the window:
        # window start or quiet-hours end, today or tomorrow.
        boundaries = []
        for day_offset in (0, 1):
            day = local.date() + timedelta(days=day_offset)
            for hour in (window_start_hour, quiet_end_hour):
                if hour >= 24:
                    continue
                boundary = datetime.combine(day, time(hour=hour), tzinfo=zone)
                if boundary.astimezone(timezone.utc) > candidate:
                    boundaries.append(boundary.astimezone(timezone.utc))
        if not boundaries:
            break
        candidate = min(boundaries)
    raise ValidationError("could not find a reply window in the next days")


def reply_window(fields: Dict[str, Any]) -> Dict[str, Any]:
    """Compute (without storing) when a reply may go to this contact."""
    tz_name = clean(fields.get("timezone"), 60)
    _zone(tz_name)
    now = parse_datetime(fields["now"], "now") if fields.get("now") \
        else datetime.now(timezone.utc)
    window_start = _hour(fields, "window_start_hour", 9)
    window_end = fields.get("window_end_hour", 21)
    if isinstance(window_end, bool) or not isinstance(window_end, int) \
            or not 1 <= window_end <= 24:
        raise ValidationError("window_end_hour must be 1-24")
    quiet_start = _hour(fields, "quiet_start_hour", 21)
    quiet_end = _hour(fields, "quiet_end_hour", 8)
    scheduled = next_reply_time(
        now, tz_name, window_start_hour=window_start,
        window_end_hour=window_end, quiet_start_hour=quiet_start,
        quiet_end_hour=quiet_end)
    zone = _zone(tz_name)
    local_now = now.astimezone(zone)
    local_scheduled = scheduled.astimezone(zone)
    return {
        "timezone": tz_name,
        "now_utc": iso(now),
        "contact_local_now": local_now.isoformat(),
        "in_reply_window_now": scheduled == now,
        "scheduled_for_utc": iso(scheduled),
        "scheduled_for_local": local_scheduled.isoformat(),
        "scheduled_for_ist": scheduled.astimezone(IST).isoformat(),
        "window_start_hour": window_start, "window_end_hour": window_end,
        "quiet_start_hour": quiet_start, "quiet_end_hour": quiet_end,
    }


def reply_dict(row: ScheduledReply) -> Dict[str, Any]:
    return {"id": row.id, "tenant_id": row.tenant_id, "lead_ref": row.lead_ref,
            "name": row.name, "phone": row.phone, "timezone": row.timezone,
            "message": row.message, "scheduled_for": iso(row.scheduled_for),
            "scheduled_for_ist": _ist(row.scheduled_for),
            "local_time": row.local_time, "status": row.status,
            "idempotency_key": row.idempotency_key,
            "created_at": iso(row.created_at)}


def _ist(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(IST).isoformat()


def queue_reply(db: Session, tenant_id: int,
                fields: Dict[str, Any]) -> ScheduledReply:
    """Queue a reply for the contact's next local window.  An
    ``idempotency_key`` makes re-queueing the same reply a no-op that
    returns the original row."""
    ensure_schema(db)
    window = reply_window(fields)
    phone = ""
    if fields.get("phone"):
        phone = normalize_phone(fields.get("phone")) or ""
        if not phone:
            raise ValidationError("phone is not valid")
    idem = opt_text(fields, "idempotency_key", 120) or None
    if idem:
        existing = db.scalar(select(ScheduledReply).where(
            ScheduledReply.tenant_id == tenant_id,
            ScheduledReply.idempotency_key == idem))
        if existing is not None:
            return existing
    row = ScheduledReply(
        tenant_id=tenant_id, lead_ref=opt_text(fields, "lead_ref", 120),
        name=opt_text(fields, "name"), phone=phone,
        timezone=window["timezone"],
        message=opt_text(fields, "message", 2000),
        scheduled_for=parse_datetime(window["scheduled_for_utc"]),
        local_time=window["scheduled_for_local"][:40],
        status="queued", idempotency_key=idem)
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(ScheduledReply).where(
            ScheduledReply.tenant_id == tenant_id,
            ScheduledReply.idempotency_key == idem))
        if existing is not None:
            return existing
        raise
    emit(db, tenant_id, "realestate.nri.reply_queued",
         "scheduled_reply:%d" % row.id,
         {"timezone": row.timezone, "scheduled_for": window["scheduled_for_utc"]})
    db.commit()
    return row


def list_replies(db: Session, tenant_id: int, *,
                 status: Optional[str] = None,
                 due_by: Optional[str] = None,
                 limit: int = 50, offset: int = 0) -> List[ScheduledReply]:
    """Queued replies; ``due_by`` (ISO datetime) = the sender's work
    queue: queued and scheduled at or before it."""
    ensure_schema(db)
    limit, offset = page(limit, offset)
    stmt = select(ScheduledReply).where(ScheduledReply.tenant_id == tenant_id)
    if due_by:
        stmt = stmt.where(
            ScheduledReply.status == "queued",
            ScheduledReply.scheduled_for
            <= parse_datetime(due_by, "due_by").replace(tzinfo=None))
    elif status:
        if status not in REPLY_STATUSES:
            raise ValidationError("unknown reply status")
        stmt = stmt.where(ScheduledReply.status == status)
    return list(db.scalars(stmt.order_by(ScheduledReply.scheduled_for,
                                         ScheduledReply.id)
                           .limit(limit).offset(offset)).all())


def set_reply_status(db: Session, tenant_id: int, reply_id: int,
                     status: str) -> ScheduledReply:
    """queued -> ready (window reached, sender may pick it up) or
    cancelled.  There is deliberately no 'sent' state here."""
    ensure_schema(db)
    row = get_row(db, ScheduledReply, tenant_id, reply_id, "scheduled reply")
    target = (status or "").strip().lower()
    if target not in ("ready", "cancelled"):
        raise ValidationError("reply status must be ready or cancelled")
    if row.status == target:
        return row
    if row.status == "cancelled":
        raise ValidationError("a cancelled reply cannot change state")
    row.status = target
    db.flush()
    emit(db, tenant_id, "realestate.nri.reply_" + target,
         "scheduled_reply:%d" % row.id, {})
    db.commit()
    return row


def mark_due_replies_ready(db: Session, tenant_id: int,
                           as_of: Optional[datetime] = None) -> int:
    """Flip every queued reply whose window has arrived to ready."""
    ensure_schema(db)
    as_of = as_of or datetime.now(timezone.utc)
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    rows = list(db.scalars(select(ScheduledReply).where(
        ScheduledReply.tenant_id == tenant_id,
        ScheduledReply.status == "queued",
        ScheduledReply.scheduled_for <= as_of.replace(tzinfo=None))).all())
    for row in rows:
        row.status = "ready"
    db.flush()
    if rows:
        emit(db, tenant_id, "realestate.nri.replies_ready", "nri_desk",
             {"count": len(rows)})
    db.commit()
    return len(rows)
