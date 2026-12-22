"""Property matching for a broker's own inventory.

Pure functions: give a lead requirement and a list of listings, get ranked matches. The same
matcher serves the WhatsApp agent, the dashboard and the tests, so a match shown to a buyer is the
match the broker's sheet actually holds.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, List, Optional


@dataclass
class Listing:
    id: str
    title: str
    locality: str
    price: int              # rupees, total
    bhk: int
    area_sqft: int = 0
    status: str = "available"
    photo_url: str = ""
    tags: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "locality": self.locality,
                "price": self.price, "bhk": self.bhk, "area_sqft": self.area_sqft,
                "status": self.status, "photo_url": self.photo_url, "tags": list(self.tags)}


@dataclass
class Requirement:
    budget: Optional[int] = None
    bhk: Optional[int] = None
    locality: str = ""
    must_have: List[str] = field(default_factory=list)


def _locality_score(listing: Listing, wanted: str) -> float:
    if not wanted:
        return 0.5
    a = listing.locality.lower().strip()
    b = wanted.lower().strip()
    if a == b:
        return 1.0
    if b in a or a in b:
        return 0.8
    return 0.0


def _budget_score(listing: Listing, budget: Optional[int]) -> float:
    if not budget:
        return 0.5
    if listing.price <= budget:
        # closer to the budget is a better fit, never above it
        return round(0.6 + 0.4 * (listing.price / budget), 3)
    over = (listing.price - budget) / budget
    return 0.0 if over > 0.10 else round(0.6 - over * 4, 3)


def score(listing: Listing, req: Requirement) -> float:
    # "available" is this module's original word; the inventory API
    # stores the same state as "active".  Both rank; archived/sold
    # (or anything else) never does.
    if listing.status not in ("available", "active"):
        return 0.0
    if req.budget and listing.price > req.budget * 1.10:
        return 0.0
    bhk = 1.0 if not req.bhk else (1.0 if listing.bhk == req.bhk else
                                   (0.4 if abs(listing.bhk - req.bhk) == 1 else 0.0))
    tags = 1.0 if not req.must_have else (
        sum(1 for t in req.must_have if t.lower() in [x.lower() for x in listing.tags])
        / len(req.must_have))
    total = 0.35 * _budget_score(listing, req.budget) + 0.30 * bhk + \
            0.20 * _locality_score(listing, req.locality) + 0.15 * tags
    return round(total, 3)


def match(req: Requirement, listings: Iterable[Listing], limit: int = 3,
          floor: float = 0.45) -> List[dict]:
    """Top matches above a floor. Empty list means we must not invent an option."""
    scored = [(score(listing, req), listing) for listing in listings]
    keep = [(s, listing) for s, listing in scored if s >= floor]
    keep.sort(key=lambda pair: (-pair[0], pair[1].price))
    return [{**listing.to_dict(), "match_score": s} for s, listing in keep[:limit]]


def _indian_format(amount: int) -> str:
    s = str(amount)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.append(head[-2:])
        head = head[:-2]
    if head:
        parts.append(head)
    return ",".join(reversed(parts)) + "," + tail


def whatsapp_text(matches: List[dict], area: str = "") -> str:
    """What the buyer receives. Two or three options, price and photo, nothing else."""
    if not matches:
        return ("Is requirement ke hisaab se abhi koi option nahi hai. "
                "Main aapko human se mila deti hoon, wo aapko naye options bhejenge.")
    lines = ["Aapke liye %d option mile%s:" % (len(matches), "" if len(matches) == 1 else " hain")]
    for i, m in enumerate(matches, 1):
        lines.append("%d. %s, %s - Rs %s" % (i, m["title"], m["locality"],
                                             _indian_format(m["price"])))
    lines.append("Photo bhej doon? Kaun sa dekhna chahenge?")
    return "\n".join(lines)
