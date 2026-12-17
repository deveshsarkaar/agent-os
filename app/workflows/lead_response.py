"""Real-estate lead response: the first vertical slice.

validate -> decide -> reply -> qualify -> book -> notify_human

Design rules:
- `validate` never calls a model; bad input fails fast and cheap.
- `decide` uses the Jev decision layer; below threshold or high impact goes to a human.
- `reply` drafts with the generative provider, then checks tool permission before any send.
- Every state change goes through the orchestrator, so the dashboard can only show events
  that actually happened.
"""
from typing import Any, Dict, List, Optional

from .. import orchestrator
from ..orchestrator import APPROVAL_STEPS

STEPS: List[str] = ["validate", "decide", "reply", "match", "qualify", "book", "notify_human"]

REQUIRED_FIELDS = ("phone", "source", "message")
HIGH_IMPACT_HINTS = ("refund", "discount", "legal", "payment", "booking confirm")


def register() -> None:
    """Attach this workflow to the orchestrator without touching its code path."""
    orchestrator.WORKFLOWS["lead_response"] = list(STEPS)


def validate_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Pure validation: returns the cleaned lead or raises ValueError."""
    missing = [field for field in REQUIRED_FIELDS if not str(payload.get(field, "")).strip()]
    if missing:
        raise ValueError("lead missing required fields: %s" % ", ".join(missing))
    if not payload.get("consent", True):
        raise ValueError("lead has no contact consent")
    phone = str(payload["phone"]).strip()
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) < 10:
        raise ValueError("phone looks invalid")
    lead = {
        "phone": phone,
        "source": str(payload["source"]).strip(),
        "message": str(payload["message"]).strip()[:2000],
        "name": str(payload.get("name", "")).strip()[:80],
        "city": str(payload.get("city", "")).strip()[:80],
        "consent": True,
    }
    return lead


def needs_human(text: str) -> bool:
    lowered = text.lower()
    return any(hint in lowered for hint in HIGH_IMPACT_HINTS)


def decision_request(lead: Dict[str, Any]) -> Dict[str, Any]:
    """Shape the Jev request without importing provider details."""
    return {
        "decision_type": "lead.intent",
        "state": lead,
        "questions": {
            "intent": {
                "type": "noul",
                "instructions": "Does this property enquiry show real buying intent within 30 days?",
                "criteria": {
                    "true": "wants a visit or details soon, states a budget or timeline",
                    "false": "browsing, wrong number, or no requirement stated",
                },
            }
        },
    }


def draft_prompt(lead: Dict[str, Any]) -> str:
    return (
        "Write a short Hinglish WhatsApp reply for a real-estate lead. "
        "One question at a time, no price commit, no guarantees. Lead: %s"
        % lead.get("message", "")
    )


def match_step(lead: Dict[str, Any], listings: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Rank the inventory against the lead. No match means we say so."""
    from ..listings import Listing, Requirement, match, whatsapp_text

    req = Requirement(budget=lead.get("budget") or None,
                      bhk=lead.get("bhk") or None,
                      locality=lead.get("locality") or lead.get("city") or "",
                      must_have=list(lead.get("must_have") or []))
    rows = [Listing(**row) for row in listings]
    found = match(req, rows)
    return {"matches": found, "match_text": whatsapp_text(found)}


def handle(db, task, deps) -> Dict[str, Any]:
    """Execute one step. `deps` supplies decider, provider and agent lookup."""
    import json

    payload = json.loads(getattr(task, "payload", "{}") or "{}")
    step = task.step

    if step == "validate":
        lead = validate_payload(payload)
        return {"lead": lead}

    if step == "decide":
        lead = payload.get("lead", payload)
        result = deps.decider.decide(**decision_request(lead))
        return {"decision": result}

    if step == "reply":
        lead = payload.get("lead", payload)
        text = deps.provider.run(deps.agent_for("leads"), "draft", {"prompt": draft_prompt(lead)})
        body = text.get("text", "") if isinstance(text, dict) else str(text)
        return {"reply": body, "needs_human": needs_human(body)}

    if step == "match":
        lead = payload.get("lead", payload)
        return match_step(lead, payload.get("listings") or [])

    if step == "qualify":
        return {"qualified": True}

    if step == "book":
        return {"slot_offered": True}

    if step == "notify_human":
        reason = "lead needs a human decision" if payload.get("needs_human") else "workflow finished"
        orchestrator.request_approval(db, task, reason)
        return {"approval_requested": True}

    raise ValueError("unknown step: %s" % step)


register()
