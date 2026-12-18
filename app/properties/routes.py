"""GET /api/properties/match — own tenant's listings ranked for a buyer."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import Base, engine, get_db
from ..models import User
from ..security import current_user, resolve_tenant
from . import PropertyListing
from .match import rank_matches

router = APIRouter(prefix="/api/properties", tags=["properties"])


@router.get("/match")
def match_properties(budget: int = Query(gt=0),
                     area: str = Query(min_length=1),
                     bhk: int = Query(ge=1),
                     user: User = Depends(current_user),
                     x_tenant_id: str = Header(default=""),
                     db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Top-5 matches (score >= 0.5) from the caller's tenant only."""
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    Base.metadata.create_all(bind=engine, tables=[PropertyListing.__table__])
    # Explicit tenant predicate: "properties" is not in the db guard's
    # auto-filtered table set, so scoping must happen here. The price band
    # prefilter mirrors match.py's +-15% drop (integer arithmetic).
    rows = db.scalars(select(PropertyListing).where(
        PropertyListing.tenant_id == tenant_id,
        PropertyListing.price * 100 >= budget * 85,
        PropertyListing.price * 100 <= budget * 115)).all()
    matches = rank_matches(list(rows), budget, area, bhk)
    return {"matches": [{"id": prop.id, "tenant_id": prop.tenant_id, "title": prop.title,
                         "area": prop.area, "price": prop.price, "bhk": prop.bhk,
                         "score": round(score, 4),
                         "created_at": prop.created_at.isoformat() if prop.created_at else None}
                        for prop, score in matches]}
