"""Deterministic fallback provider.

Every decision type must have a rule path, so the platform still works with no
external decision service, in tests, and during a provider outage.
"""
import re
from typing import Any, Dict, List

from .types import DecisionRequest, QuestionType

BUY_SIGNALS = ("price", "cost", "kitna", "rate", "quote", "buy", "book", "visit", "site visit", "emi")
SPAM_SIGNALS = ("unsubscribe", "crypto", "loan offer", "seo services", "guest post", "click here")
RISK_SIGNALS = ("refund", "legal", "court", "cancel", "angry", "complaint", "delete", "refund chahiye")
URGENT_SIGNALS = ("today", "abhi", "urgent", "immediately", "asap", "aaj")


def _text(value: Any) -> str:
    return (value if isinstance(value, str) else str(value)).lower()


def _noul(question, text: str) -> Dict[str, Any]:
    qid = question.id
    if qid in ("is_lead", "buying_intent", "is_buying_intent"):
        hit = any(s in text for s in BUY_SIGNALS)
    elif qid in ("is_spam", "spam"):
        hit = any(s in text for s in SPAM_SIGNALS)
    elif qid in ("is_risky", "needs_human", "is_high_risk"):
        hit = any(s in text for s in RISK_SIGNALS)
    elif qid in ("is_urgent", "urgent"):
        hit = any(s in text for s in URGENT_SIGNALS)
    else:
        hit = bool(re.search(r"\?|chahiye|need", text))
    prob = 0.88 if hit else 0.12
    return {"noul": prob, "confidence": max(prob, 1 - prob)}


def _choice(question, text: str) -> Dict[str, Any]:
    options: List[str] = list((question.criteria or {}).keys()) or ["other"]
    table = {
        "intent": [("book_visit", ("visit", "site visit", "booking")), ("ask_price", ("price", "rate", "cost")),
                   ("ask_details", ("details", "brochure", "photos")), ("not_interested", ("not interested", "wrong number"))],
        "priority": [("high", URGENT_SIGNALS), ("low", ("later", "next month", "someday"))],
        "route": [("calling", ("call", "phone")), ("outreach", ("email", "whatsapp")), ("support", ("help", "issue"))],
        "risk": [("high", RISK_SIGNALS), ("medium", ("delay", "late")), ("low", ())],
    }
    key = question.id.split(".")[-1]
    chosen = options[0]
    for option, signals in table.get(key, []):
        if option in options and any(s in text for s in signals):
            chosen = option
            break
    scores = {o: (0.8 if o == chosen else round(0.2 / max(len(options) - 1, 1), 3)) for o in options}
    return {"choice": chosen, "probabilities": scores, "confidence": 0.8}


def _score(question, text: str) -> Dict[str, Any]:
    levels = question.criteria or ["low", "medium", "high"]
    idx = 1
    if any(s in text for s in URGENT_SIGNALS + RISK_SIGNALS):
        idx = len(levels) - 1
    elif any(s in text for s in ("later", "someday", "no hurry")):
        idx = 0
    return {"score": idx, "probabilities": {levels[i]: (0.75 if i == idx else 0.125) for i in range(len(levels))},
            "confidence": 0.75}


class RuleProvider:
    name = "rules"

    def decide(self, request: DecisionRequest) -> Dict[str, Any]:
        text = _text(request.input)
        answers: Dict[str, Dict[str, Any]] = {}
        for question in request.questions:
            if question.type == QuestionType.NOUL:
                answers[question.id] = _noul(question, text)
            elif question.type == QuestionType.CHOICE:
                answers[question.id] = _choice(question, text)
            else:
                answers[question.id] = _score(question, text)
        confidence = min(a.get("confidence", 0.5) for a in answers.values()) if answers else 0.0
        return {"answers": answers, "confidence": confidence, "raw": {"provider": self.name}}
