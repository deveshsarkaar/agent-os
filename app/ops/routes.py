"""Ops API: metrics, alerts, daily ops digest, audit export.

Auth follows app.security: bearer token required everywhere; the
tenant is resolved from server-side membership (a forged X-Tenant-Id
falls back to the caller's own tenant, never another tenant's).
Metrics/alerts are app-level aggregates with no tenant labels.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import current_user, resolve_tenant
from . import alerts as alerts_mod
from . import flow_observability as flow_mod
from . import metrics as metrics_mod
from .audit_export import MAX_LIMIT, query_audit, to_csv
from .digest import build_ops_digest

router = APIRouter(prefix="/api/ops", tags=["ops"])


def _tenant(user, db, x_tenant_id):
    return resolve_tenant(user, db, x_tenant_id)


@router.get("/metrics")
def metrics(user: User = Depends(current_user),
            db: Session = Depends(get_db),
            x_tenant_id: str = Header(default="")):
    _tenant(user, db, x_tenant_id)  # auth + membership gate
    return metrics_mod.REGISTRY.snapshot()


@router.get("/alerts")
def alerts(limit: int = Query(default=20, ge=1, le=100),
           user: User = Depends(current_user),
           db: Session = Depends(get_db),
           x_tenant_id: str = Header(default="")):
    _tenant(user, db, x_tenant_id)
    return {"alerts": alerts_mod.ENGINE.recent(limit),
            "rules": [{"name": rule.name, "threshold": rule.threshold,
                       "window_seconds": rule.window_seconds,
                       "cooldown_seconds": rule.cooldown_seconds,
                       "severity": rule.severity}
                      for rule in alerts_mod.ENGINE.rules.values()]}


@router.get("/flow-runs")
def flow_runs(limit: int = Query(default=50, ge=1, le=200),
              outcome: str = Query(default=""),
              user: User = Depends(current_user),
              db: Session = Depends(get_db),
              x_tenant_id: str = Header(default="")):
    """Recent real-estate/presales flow runs, failures included.

    App-level view-model (flow/outcome/duration/error code only, no
    tenant labels or payloads); an empty ring answers an honest
    ``empty_reason`` instead of pretending everything is green.
    """
    _tenant(user, db, x_tenant_id)
    if outcome and outcome not in ("success", "failure"):
        raise HTTPException(status_code=422,
                            detail="outcome must be success or failure")
    return flow_mod.recent_flow_runs(limit=limit, outcome=outcome or None)


@router.get("/digest")
def digest(day: str = Query(default=""),
           user: User = Depends(current_user),
           db: Session = Depends(get_db),
           x_tenant_id: str = Header(default="")):
    tenant_id = _tenant(user, db, x_tenant_id)
    try:
        return build_ops_digest(
            db, tenant_id, day=day or None,
            metrics_snapshot=metrics_mod.REGISTRY.snapshot(),
            recent_alerts=alerts_mod.ENGINE.recent(5))
    except ValueError:
        raise HTTPException(status_code=422,
                            detail="day must be YYYY-MM-DD") from None


def _parse_dt(value: str, field: str):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail="%s must be ISO-8601 datetime" % field) from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


@router.get("/audit/export")
def audit_export(format: str = Query(default="json"),
                 date_from: str = Query(default=""),
                 date_to: str = Query(default=""),
                 action: str = Query(default=""),
                 actor: str = Query(default=""),
                 limit: int = Query(default=100, ge=1, le=MAX_LIMIT),
                 offset: int = Query(default=0, ge=0),
                 user: User = Depends(current_user),
                 db: Session = Depends(get_db),
                 x_tenant_id: str = Header(default="")):
    tenant_id = _tenant(user, db, x_tenant_id)
    if format not in ("json", "csv"):
        raise HTTPException(status_code=422,
                            detail="format must be json or csv")
    rows, total = query_audit(
        db, tenant_id, date_from=_parse_dt(date_from, "date_from"),
        date_to=_parse_dt(date_to, "date_to"), action=action, actor=actor,
        limit=limit, offset=offset)
    if format == "csv":
        return PlainTextResponse(
            to_csv(rows), media_type="text/csv",
            headers={"Content-Disposition":
                     'attachment; filename="audit-export.csv"',
                     "X-Total-Count": str(total)})
    return {"tenant_id": tenant_id, "total": total, "limit": limit,
            "offset": offset, "events": rows}
