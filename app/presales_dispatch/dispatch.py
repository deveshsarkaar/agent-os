"""Dispatch-plan builder: the last re-check before a queued touch.

Queueing (app.presales_nurturing, #182) and approval both check stop
conditions, but a lead can book a visit, opt out, be won/lost or
exhaust max attempts *after* approval and before the touch is due.
``build_dispatch_plan`` therefore re-checks every due item at
dispatch-plan time and window-adjusts what survives:

- ``stopped``           -- stop condition hit; caller cancels the item.
- ``deferred``          -- outside the call daytime window / message
                           quiet hours; ``scheduled_at`` is the next
                           allowed instant in the region timezone.
- ``awaiting_approval`` -- inside the window but not yet approved.
- ``ready``             -- approved and inside the window.

Every outcome is ``send_mode="queued_only"``: a dispatch plan never
sends a message or places a call. Delivery stays with the existing
consent/approval + channel-adapter path.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Mapping, Optional

from ..presales_nurturing import planner
from .windows import WindowConfig, is_allowed, next_allowed_at

# Kinds whose whole point is a lead in a stop state (recycling exists
# because the lead is lost); that one reason does not stop them, every
# other stop condition still does. Mirrors decide_queue_item.
_EXEMPT = {"recycling": {"lost"},
           "lead_reply": {"lost", "visit_booked"},
           "visit_reminder": {"visit_booked"}}


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(
        tzinfo=timezone.utc)


def dispatch_stop_reason(item: Mapping[str, Any],
                         lead: Mapping[str, Any],
                         attempts: int = 0,
                         max_attempts: int = planner.DEFAULT_MAX_ATTEMPTS
                         ) -> Optional[str]:
    exempt = _EXEMPT.get(str(item.get("kind") or ""), set())
    probe = dict(lead)
    while True:
        reason = planner.stop_reason(probe, attempts=attempts,
                                     max_attempts=max_attempts)
        if reason is None or reason not in exempt:
            return reason
        # Clear the exempt condition and re-check the remaining ones.
        if reason == "lost":
            probe["status"] = "qualified"
        elif reason == "visit_booked":
            probe["visit_booked"] = False
            if str(probe.get("status") or "").lower() == "visit_booked":
                probe["status"] = "qualified"
        else:  # pragma: no cover - exempt set only holds the two above
            return reason


def build_dispatch_plan(items: Iterable[Mapping[str, Any]],
                        leads_by_id: Mapping[Any, Mapping[str, Any]],
                        now: Optional[datetime] = None,
                        config: Optional[WindowConfig] = None,
                        attempts_by_lead: Optional[Mapping[Any, int]] = None,
                        max_attempts: int = planner.DEFAULT_MAX_ATTEMPTS
                        ) -> Dict[str, Any]:
    """Plan due queue items; pure and deterministic for a given ``now``."""
    cfg = config or WindowConfig()
    moment = _aware(now) or datetime.now(timezone.utc)
    attempts_map = attempts_by_lead or {}
    planned = []
    counts = {"ready": 0, "awaiting_approval": 0, "deferred": 0,
              "stopped": 0, "not_due": 0}
    for item in items:
        lead_id = item.get("lead_id")
        lead = leads_by_id.get(lead_id) or leads_by_id.get(str(lead_id)) \
            or {}
        channel = str(item.get("channel") or "whatsapp").lower()
        due = _aware(item.get("due_at")) \
            if isinstance(item.get("due_at"), datetime) else None
        entry: Dict[str, Any] = {
            "task_id": item.get("id"), "lead_id": lead_id,
            "kind": item.get("kind"), "channel": channel,
            "template_key": item.get("template_key"),
            "approval_status": item.get("approval_status") or "pending",
            "send_mode": "queued_only",
            "due_at": due.isoformat() if due else item.get("due_at"),
            "scheduled_at": None, "stop_reason": None,
            "defer_reason": None,
        }
        reason = dispatch_stop_reason(
            item, lead,
            attempts=int(attempts_map.get(
                lead_id, attempts_map.get(str(lead_id), 0)) or 0),
            max_attempts=max_attempts)
        if reason is not None:
            entry.update(status="stopped", stop_reason=reason)
        elif due is not None and due > moment:
            entry.update(status="not_due",
                         scheduled_at=next_allowed_at(
                             channel, due, cfg).isoformat())
        elif not is_allowed(channel, moment, cfg):
            entry.update(
                status="deferred",
                defer_reason=("outside_call_window" if channel == "call"
                              else "quiet_hours"),
                scheduled_at=next_allowed_at(
                    channel, moment, cfg).isoformat())
        elif entry["approval_status"] != "approved":
            entry.update(status="awaiting_approval",
                         scheduled_at=moment.isoformat())
        else:
            entry.update(status="ready", scheduled_at=moment.isoformat())
        counts[entry["status"]] += 1
        planned.append(entry)
    return {"at": moment.isoformat(), "window": cfg.describe(),
            "max_attempts": max_attempts, "counts": counts,
            "items": planned, "send_mode": "queued_only",
            "empty_reason": None if planned else "queue_empty"}
