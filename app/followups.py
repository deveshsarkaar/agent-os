"""When to touch a lead again, and when to shout for a human.

The rules are data, not code paths: a broker can change the days without a deploy. Anything hot
goes to the owner's WhatsApp immediately; nothing here sends by itself.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

SEQUENCE: List[Dict[str, object]] = [
    {"day": 1, "action": "value", "channel": "whatsapp", "note": "ek useful option ya price update"},
    {"day": 3, "action": "check_in", "channel": "whatsapp", "note": "dekha ya nahi, koi sawaal"},
    {"day": 7, "action": "new_options", "channel": "whatsapp", "note": "naye listings"},
    {"day": 10, "action": "email", "channel": "email", "note": "ek page ka summary, email par"},
]

HOT_SCORE = 70
STALE_HOURS = 48
# Terminal stages never get another touch or call alert.  "won"/"lost"
# are the lead-pipeline words (app.leads.status); "closed" is kept for
# callers that still use the older word.
TERMINAL_STAGES = frozenset({"won", "lost", "closed"})


@dataclass
class LeadState:
    score: int
    stage: str
    last_contact_at: Optional[datetime] = None
    touches: int = 0
    opted_out: bool = False


def due_touch(lead: LeadState, now: Optional[datetime] = None) -> Optional[Dict[str, object]]:
    """The next touch that is due, or None. Never returns a touch after an opt-out."""
    if lead.opted_out or lead.stage in TERMINAL_STAGES:
        return None
    now = now or datetime.now(timezone.utc)
    if lead.last_contact_at is None:
        return None
    if lead.touches >= len(SEQUENCE):
        return None
    plan = SEQUENCE[lead.touches]
    due_at = lead.last_contact_at + timedelta(days=int(plan["day"]))
    if now < due_at:
        return None
    return {**plan, "due_at": due_at.isoformat(), "step": lead.touches + 1}


def needs_call(lead: LeadState, now: Optional[datetime] = None) -> bool:
    """A hot lead that has gone quiet is a phone call, not another message."""
    now = now or datetime.now(timezone.utc)
    if lead.opted_out or lead.stage in TERMINAL_STAGES or lead.score < HOT_SCORE:
        return False
    if lead.last_contact_at is None:
        return False
    return (now - lead.last_contact_at) >= timedelta(hours=STALE_HOURS)


def alert_text(lead_name: str, score: int, interest: str = "") -> str:
    tail = " (%s)" % interest if interest else ""
    return "Hot lead: %s, score %d%s. Abhi call karo." % (lead_name, score, tail)


def to_dict(plan: Dict[str, object]) -> Dict[str, object]:
    return dict(plan)
