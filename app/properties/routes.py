"""Property inventory CRUD + buyer matching under /api/properties.

``GET /api/properties/match`` keeps its exact pre-existing contract
(same query params, same response fields); it now only ranks *active*
listings.  Inventory CRUD is additive and tenant-scoped: another
tenant's property id answers 404, never 403.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import current_user, resolve_tenant
from . import service
from .match import rank_matches

router = APIRouter(prefix="/api/properties", tags=["properties"])


class PropertyCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    area: Optional[str] = Field(default=None, max_length=120)
    locality: Optional[str] = Field(default=None, max_length=120)
    city: str = Field(default="", max_length=120)
    property_type: str = Field(default="", max_length=60)
    price: int = Field(gt=0)
    bhk: int = Field(ge=1, le=50)
    bathrooms: Optional[int] = Field(default=None, ge=0, le=50)
    area_sqft: Optional[int] = Field(default=None, gt=0)
    description: str = Field(default="", max_length=4000)
    status: str = Field(default="active", max_length=20)


class PropertyUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    area: Optional[str] = Field(default=None, max_length=120)
    locality: Optional[str] = Field(default=None, max_length=120)
    city: Optional[str] = Field(default=None, max_length=120)
    property_type: Optional[str] = Field(default=None, max_length=60)
    price: Optional[int] = Field(default=None, gt=0)
    bhk: Optional[int] = Field(default=None, ge=1, le=50)
    bathrooms: Optional[int] = Field(default=None, ge=0, le=50)
    area_sqft: Optional[int] = Field(default=None, gt=0)
    description: Optional[str] = Field(default=None, max_length=4000)
    status: Optional[str] = Field(default=None, max_length=20)


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except service.ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


# Declared before /{property_id} so "match" is never parsed as an id.
@router.get("/match")
def match_properties(budget: int = Query(gt=0),
                     area: str = Query(min_length=1),
                     bhk: int = Query(ge=1),
                     user: User = Depends(current_user),
                     x_tenant_id: str = Header(default=""),
                     db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Top-5 matches (score >= 0.5) from the caller's tenant only.

    Only active listings rank; archived/sold inventory never matches.
    """
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    rows = service.active_for_match(db, tenant_id, budget)
    matches = rank_matches(rows, budget, area, bhk)
    return {"matches": [{"id": prop.id, "tenant_id": prop.tenant_id, "title": prop.title,
                         "area": prop.area, "price": prop.price, "bhk": prop.bhk,
                         "score": round(score, 4),
                         "created_at": prop.created_at.isoformat() if prop.created_at else None}
                        for prop, score in matches]}


@router.get("")
def list_properties(status: Optional[str] = Query(default=None),
                    area: Optional[str] = Query(default=None),
                    locality: Optional[str] = Query(default=None),
                    city: Optional[str] = Query(default=None),
                    property_type: Optional[str] = Query(default=None),
                    bhk: Optional[int] = Query(default=None, ge=1),
                    min_price: Optional[int] = Query(default=None, ge=0),
                    max_price: Optional[int] = Query(default=None, ge=0),
                    q: Optional[str] = Query(default=None, max_length=120),
                    limit: int = Query(default=50, ge=1, le=service.MAX_LIMIT),
                    offset: int = Query(default=0, ge=0),
                    user: User = Depends(current_user),
                    x_tenant_id: str = Header(default=""),
                    db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    rows, total = _call(
        service.list_properties, db, tenant_id, status=status,
        area=area or locality, city=city, property_type=property_type,
        bhk=bhk, min_price=min_price, max_price=max_price, q=q,
        limit=limit, offset=offset)
    return {"properties": [service.property_dict(row) for row in rows],
            "total": total, "limit": limit, "offset": offset}


@router.post("", status_code=201)
def create_property(req: PropertyCreate,
                    user: User = Depends(current_user),
                    x_tenant_id: str = Header(default=""),
                    db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    prop = _call(service.create_property, db, tenant_id, req.model_dump())
    return service.property_dict(prop)


@router.get("/{property_id}")
def get_property(property_id: int,
                 user: User = Depends(current_user),
                 x_tenant_id: str = Header(default=""),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    return service.property_dict(_call(service.get_property, db, tenant_id, property_id))


@router.patch("/{property_id}")
def update_property(property_id: int, req: PropertyUpdate,
                    user: User = Depends(current_user),
                    x_tenant_id: str = Header(default=""),
                    db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    prop = _call(service.update_property, db, tenant_id, property_id,
                 req.model_dump(exclude_unset=True))
    return service.property_dict(prop)


@router.post("/{property_id}/archive")
def archive_property(property_id: int,
                     user: User = Depends(current_user),
                     x_tenant_id: str = Header(default=""),
                     db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = resolve_tenant(user, db, x_tenant_id)
    prop = _call(service.archive_property, db, tenant_id, property_id)
    return service.property_dict(prop)
