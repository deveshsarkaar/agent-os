"""GET/PUT /api/budgets — the tenant's monthly limits and current usage.

GET is demo-readable (demo tenant, read-only, like the other demo GETs);
PUT needs a real authenticated tenant. A limit of null means unlimited.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..security import current_tenant_id, demo_read_tenant_id
from .service import get_budget, limits_of, set_limits, usage

router = APIRouter(tags=["budgets"])


class BudgetRequest(BaseModel):
    leads: int | None = Field(default=None, ge=0)
    runs: int | None = Field(default=None, ge=0)
    messages: int | None = Field(default=None, ge=0)


def _payload(db: Session, tenant_id: int) -> dict:
    return {"tenant_id": tenant_id,
            "limits": limits_of(get_budget(db, tenant_id)),
            "usage": usage(db, tenant_id)}


@router.get("/api/budgets")
def read_budget(tenant_id: int = Depends(demo_read_tenant_id),
                db: Session = Depends(get_db)) -> dict:
    return _payload(db, tenant_id)


@router.put("/api/budgets")
def write_budget(req: BudgetRequest,
                 tenant_id: int = Depends(current_tenant_id),
                 db: Session = Depends(get_db)) -> dict:
    try:
        set_limits(db, tenant_id, req.model_dump(), actor="api")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return _payload(db, tenant_id)
