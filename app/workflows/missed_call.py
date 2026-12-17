"""Missed-call rescue: the broker loses the least money here.

A call rings out, and within seconds the caller gets a Hinglish WhatsApp with the two things
that matter: an apology and two visit slots. Nothing is promised that a human has not approved.

Steps: validate -> reply -> book -> notify_human
"""
from typing import Any, Dict, List

from .. import orchestrator

STEPS: List[str] = ["validate", "reply", "book", "notify_human"]

TEMPLATE = (
    "Namaste {name}, {broker} se baat nahi ho payi, sorry. "
    "Aap {interest} dekh rahe the na? Main do slot de sakti hoon: {slot_one} ya {slot_two}. "
    "Kaun sa theek rahega?"
)


def register() -> None:
    orchestrator.WORKFLOWS["missed_call"] = list(STEPS)


def validate_missed_call(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Pure validation for a missed call event."""
    phone = str(payload.get("phone", "")).strip()
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) < 10:
        raise ValueError("caller number looks invalid")
    if payload.get("consent") is False:
        raise ValueError("caller has withdrawn consent")
    return {
        "phone": phone,
        "name": str(payload.get("name", "")).strip() or "ji",
        "interest": str(payload.get("interest", "")).strip() or "property",
        "missed_at": payload.get("missed_at", ""),
        "ring_seconds": int(payload.get("ring_seconds", 0) or 0),
    }


def draft_reply(payload: Dict[str, Any], broker: str = "Ghar Leads",
                slots: List[str] | None = None) -> str:
    """The message the caller receives. No price, no promise, two slots only."""
    slots = slots or ["kal 11 baje", "kal 5 baje"]
    clean = validate_missed_call(payload)
    return TEMPLATE.format(name=clean["name"], broker=broker, interest=clean["interest"],
                           slot_one=slots[0], slot_two=slots[1])


def needs_human(payload: Dict[str, Any]) -> bool:
    """Angry callers and legal talk never get an automatic reply."""
    text = " ".join(str(v) for v in payload.values()).lower()
    return any(word in text for word in ("legal", "court", "refund", "fraud", "police"))
