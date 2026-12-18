"""Daily counts summary: leads, runs, approvals — tenant scoped, zero-filled."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import Base, engine
from ..leads import Lead
from ..models import Approval, WorkflowRun


def _counts(db: Session, model: Any, tenant_id: int, start: datetime) -> Dict[str, int]:
    rows = db.execute(
        select(func.date(model.created_at), func.count())
        .where(model.tenant_id == tenant_id, model.created_at >= start)
        .group_by(func.date(model.created_at))).all()
    return {str(day): int(count) for day, count in rows}


def build_summary(db: Session, tenant_id: int, days: int = 7) -> Dict[str, Any]:
    Base.metadata.create_all(bind=engine, tables=[Lead.__table__])
    today = datetime.now(timezone.utc).date()
    start_day = today - timedelta(days=days - 1)
    start = datetime(start_day.year, start_day.month, start_day.day,
                     tzinfo=timezone.utc)
    leads = _counts(db, Lead, tenant_id, start)
    runs = _counts(db, WorkflowRun, tenant_id, start)
    approvals = _counts(db, Approval, tenant_id, start)
    series: List[Dict[str, Any]] = []
    for offset in range(days):
        day = (start_day + timedelta(days=offset)).isoformat()
        series.append({"date": day, "leads": leads.get(day, 0),
                       "runs": runs.get(day, 0),
                       "approvals": approvals.get(day, 0)})
    return {"tenant_id": tenant_id, "days": days, "series": series}
