"""Explainable lead scoring (item 7).

Every point carries a human-readable reason, so a presales manager
can see *why* a lead is hot — and what is missing. An optional Jev
score may be blended in as one labelled signal (capped weight); it
is never required and never silently overrides the rule score.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .enrichment import Enrichment

HOT_AT = 70
WARM_AT = 40
JEV_WEIGHT = 0.2  # at most 20 of 100 points can come from Jev


@dataclass
class Score:
    score: int
    grade: str
    reasons: List[Dict[str, Any]] = field(default_factory=list)
    next_best_action: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"score": self.score, "grade": self.grade,
                "reasons": self.reasons,
                "next_best_action": self.next_best_action}


def grade_for(score: int) -> str:
    if score >= HOT_AT:
        return "hot"
    if score >= WARM_AT:
        return "warm"
    return "cold"


def score_lead(enrichment: Enrichment, *, status: str = "new",
               has_phone: bool = True, source: str = "",
               jev_score: Optional[int] = None) -> Score:
    reasons: List[Dict[str, Any]] = []

    def add(signal: str, points: int, reason: str) -> None:
        reasons.append({"signal": signal, "points": points, "reason": reason})

    if enrichment.budget_max:
        add("budget", 25, "Budget stated up to Rs %s" % format(enrichment.budget_max, ","))
        if enrichment.budget_min:
            add("budget_range", 5, "Budget range given, not just a ceiling")
    else:
        add("budget", 0, "No budget stated yet — ask on first call")
    if enrichment.location or enrichment.city:
        add("location", 20, "Location stated: %s" % (enrichment.location or enrichment.city))
    else:
        add("location", 0, "No location stated yet")
    if enrichment.intent in ("buy", "rent"):
        add("intent", 20, "Clear %s intent" % enrichment.intent)
    elif enrichment.intent in ("sell", "invest"):
        add("intent", 12, "%s intent — route to the right desk" % enrichment.intent)
    else:
        add("intent", 0, "Intent not stated yet")
    if enrichment.timeline_days is not None:
        if enrichment.timeline_days <= 30:
            add("timeline", 15, "Wants to move within %d days" % enrichment.timeline_days)
        elif enrichment.timeline_days <= 90:
            add("timeline", 8, "Timeline about %d days" % enrichment.timeline_days)
        else:
            add("timeline", 3, "Long timeline (%d days)" % enrichment.timeline_days)
    else:
        add("timeline", 0, "No timeline stated yet")
    if enrichment.bhk:
        add("configuration", 5, "%d BHK specified" % enrichment.bhk)
    if has_phone:
        add("contact", 5, "Phone number on file")
    if status in ("qualified", "visit_booked", "negotiation"):
        add("stage", 10, "Already at stage '%s'" % status)
    elif status == "contacted":
        add("stage", 5, "Already contacted once")
    elif status in ("won", "lost"):
        add("stage", 0, "Terminal stage '%s' — no presales action" % status)

    rule_score = sum(r["points"] for r in reasons)
    total = rule_score
    if jev_score is not None:
        jev_points = round(max(0, min(100, jev_score)) * JEV_WEIGHT)
        add("jev", jev_points,
            "Optional Jev layer scored %d/100 (capped at %d points)"
            % (jev_score, round(100 * JEV_WEIGHT)))
        total = round(rule_score * (1 - JEV_WEIGHT)) + jev_points
    total = max(0, min(100, total))
    grade = grade_for(total)
    if status in ("won", "lost"):
        action = "No action — lead is %s" % status
    elif grade == "hot":
        action = "Call now and offer a site visit"
    elif not enrichment.budget_max:
        action = "Call to confirm budget, location and intent"
    elif grade == "warm":
        action = "Send matching options, then call within 24 hours"
    else:
        action = "Nurture with options; re-score after first reply"
    return Score(score=total, grade=grade, reasons=reasons,
                 next_best_action=action)
