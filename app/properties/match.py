"""Pure property-match scoring: no DB, no I/O.

Weights: budget fit 0.4, area 0.3, bhk 0.3 (total 1.0).

- Budget: price must lie within +-15% of the buyer's budget; outside that
  band the listing is dropped outright (score ``None``), however well it
  matches on area/bhk. Inside the band the budget component decays linearly
  from the full 0.4 at price == budget to 0 at either +-15% edge, so closer
  prices rank higher.
- Area: case-insensitive (and whitespace-trimmed) equality earns 0.3.
- BHK: exact earns 0.3; one extra room (bhk == wanted + 1) earns half, 0.15;
  anything else earns 0.

Listings scoring below 0.5 are dropped; survivors sort by score descending
(ties: closer price first, then lower id) and only the top 5 are returned.
"""
from __future__ import annotations

from typing import Any, List, Optional, Tuple

BUDGET_WEIGHT = 0.4
AREA_WEIGHT = 0.3
BHK_WEIGHT = 0.3
BUDGET_TOLERANCE = 0.15
MIN_SCORE = 0.5
TOP_N = 5


def score_property(price: int, area: str, bhk: int,
                   budget: int, wanted_area: str, wanted_bhk: int) -> Optional[float]:
    """Score one listing, or ``None`` when the price is outside +-15%."""
    if budget <= 0:
        return None
    # Integer arithmetic for the band check: no float boundary surprises.
    if price * 100 < budget * 85 or price * 100 > budget * 115:
        return None
    budget_fit = BUDGET_WEIGHT * (1.0 - abs(price - budget) / (BUDGET_TOLERANCE * budget))
    area_fit = AREA_WEIGHT if area.strip().casefold() == wanted_area.strip().casefold() else 0.0
    if bhk == wanted_bhk:
        bhk_fit = BHK_WEIGHT
    elif bhk == wanted_bhk + 1:
        bhk_fit = BHK_WEIGHT / 2
    else:
        bhk_fit = 0.0
    return budget_fit + area_fit + bhk_fit


def rank_matches(properties: List[Any], budget: int, wanted_area: str,
                 wanted_bhk: int, limit: int = TOP_N) -> List[Tuple[Any, float]]:
    """Score, drop (<0.5 or out of budget band), sort desc, keep top ``limit``.

    ``properties`` items need ``price``, ``area`` and ``bhk`` attributes
    (``id`` is used only as a stable tie-breaker when present).
    """
    scored: List[Tuple[Any, float]] = []
    for prop in properties:
        score = score_property(prop.price, prop.area, prop.bhk,
                               budget, wanted_area, wanted_bhk)
        if score is not None and score >= MIN_SCORE:
            scored.append((prop, score))
    scored.sort(key=lambda item: (-item[1], abs(item[0].price - budget),
                                  getattr(item[0], "id", 0) or 0))
    return scored[:limit]
