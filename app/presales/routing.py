"""Tenant-scoped lead routing (item 7).

Rules, in order: agent must be active and under capacity; then
language match, location match and budget-band fit score the agent,
and current load (already-assigned leads) breaks ties toward the
least loaded. Every decision returns its reasons; when nobody fits,
the lead stays honestly unassigned instead of being forced.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from . import PresalesAgent
from .enrichment import Enrichment


@dataclass
class RoutingDecision:
    agent_id: Optional[int]
    agent_name: str = ""
    reasons: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"assigned_agent_id": self.agent_id,
                "assigned_agent_name": self.agent_name,
                "routing_reasons": self.reasons}


def _keys(value: str) -> set:
    return {part.strip().lower() for part in (value or "").split(",") if part.strip()}


def route_lead(enrichment: Enrichment, agents: Sequence[PresalesAgent],
               loads: Dict[int, int]) -> RoutingDecision:
    scored = []
    for agent in agents:
        if not agent.active:
            continue
        load = loads.get(agent.id, 0)
        if load >= agent.capacity:
            continue
        reasons: List[Dict[str, Any]] = []
        points = 0
        languages = _keys(agent.languages)
        if enrichment.language and enrichment.language in languages:
            points += 30
            reasons.append({"rule": "language", "points": 30,
                            "reason": "Speaks %s" % enrichment.language})
        elif enrichment.language and languages:
            reasons.append({"rule": "language", "points": 0,
                            "reason": "Does not list %s" % enrichment.language})
        locations = _keys(agent.locations)
        lead_places = {p.lower() for p in (enrichment.location, enrichment.city) if p}
        if lead_places & locations:
            points += 30
            reasons.append({"rule": "location", "points": 30,
                            "reason": "Covers %s" % ", ".join(sorted(lead_places & locations))})
        elif lead_places and locations:
            reasons.append({"rule": "location", "points": 0,
                            "reason": "Does not cover %s" % ", ".join(sorted(lead_places))})
        budget = enrichment.budget_max
        if budget and (agent.budget_min is not None or agent.budget_max is not None):
            lo_ok = agent.budget_min is None or budget >= agent.budget_min
            hi_ok = agent.budget_max is None or budget <= agent.budget_max
            if lo_ok and hi_ok:
                points += 25
                reasons.append({"rule": "budget", "points": 25,
                                "reason": "Budget Rs %s inside agent band"
                                          % format(budget, ",")})
            else:
                reasons.append({"rule": "budget", "points": 0,
                                "reason": "Budget outside agent band"})
        load_points = max(0, 15 - load)
        points += load_points
        reasons.append({"rule": "load", "points": load_points,
                        "reason": "Currently handling %d of %d leads"
                                  % (load, agent.capacity)})
        scored.append((points, -load, -agent.id, agent, reasons))
    if not scored:
        return RoutingDecision(
            agent_id=None,
            reasons=[{"rule": "pool", "points": 0,
                      "reason": "No active presales agent with free capacity "
                                "in this tenant — lead left unassigned"}])
    scored.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    _points, _neg_load, _neg_id, agent, reasons = scored[0]
    return RoutingDecision(agent_id=agent.id, agent_name=agent.name,
                           reasons=reasons)
