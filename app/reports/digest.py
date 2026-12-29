"""Aaj ka digest: leads, runs, approvals, conversions — tenant scoped.

Conversions asli hain: aaj status_changed_at ke saath won hue leads ka count.

Revenue-loop keys (visits/follow-ups/replies/inventory) are additive;
pre-existing keys and the opening text are unchanged.  Untracked
metrics are null, never 0 (see app.reports.metrics).
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..leads import Lead
from ..models import Approval, WorkflowRun
from .metrics import ensure_report_tables, window_metrics

CONVERSIONS_NOTE = ""


def _count_today(db: Session, model: Any, tenant_id: int,
                 start: datetime, end: datetime) -> int:
    return int(db.scalar(
        select(func.count()).select_from(model).where(
            model.tenant_id == tenant_id,
            model.created_at >= start,
            model.created_at < end)) or 0)


def build_digest(db: Session, tenant_id: int,
                 now: Optional[datetime] = None) -> Dict[str, Any]:
    ensure_report_tables(db)
    today = (now or datetime.now(timezone.utc)).date()
    start = datetime.combine(today, time.min, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    leads_today = _count_today(db, Lead, tenant_id, start, end)
    runs_today = _count_today(db, WorkflowRun, tenant_id, start, end)
    approvals_created_today = _count_today(db, Approval, tenant_id, start, end)
    # Pending = abhi decision baaki hai, chahe approval kabhi bhi bana ho;
    # ye aaj-bane approvals se alag number hai.
    conversions_today = int(db.scalar(
        select(func.count()).select_from(Lead).where(
            Lead.tenant_id == tenant_id,
            Lead.status == "won",
            Lead.status_changed_at >= start,
            Lead.status_changed_at < end)) or 0)
    metrics = window_metrics(db, tenant_id, start, end)
    approvals_pending = metrics["approvals_pending"]
    text = (
        "Aaj (%s) %d naye leads aaye aur %d workflow runs chale. "
        "Aaj %d approvals bane, aur abhi kul %d approvals pending hain "
        "jinpar decision lena baaki hai. "
        "Aaj %d conversions (won leads) hue. "
        "Aaj %d site visits book hue, %d complete hue aur %d no-show rahe. "
        "Abhi %d follow-ups due hain."
        % (today.isoformat(), leads_today, runs_today,
           approvals_created_today, approvals_pending, conversions_today,
           metrics["visits_booked"], metrics["visits_completed"],
           metrics["visits_no_show"], metrics["followups_due"]))
    return {
        "tenant_id": tenant_id,
        "date": today.isoformat(),
        "leads_today": leads_today,
        "runs_today": runs_today,
        "approvals_created_today": approvals_created_today,
        "approvals_pending": approvals_pending,
        "conversions_today": conversions_today,
        "conversions_note": CONVERSIONS_NOTE,
        "replies_today": metrics["replies"],
        "visits_booked_today": metrics["visits_booked"],
        "visits_completed_today": metrics["visits_completed"],
        "visits_no_show_today": metrics["visits_no_show"],
        "visits_cancelled_today": metrics["visits_cancelled"],
        "followups_due": metrics["followups_due"],
        "followups_completed_today": metrics["followups_completed"],
        "inventory": metrics["inventory"],
        "visit_completion_rate": metrics["visit_completion_rate"],
        "lead_to_visit_rate": metrics["lead_to_visit_rate"],
        "text": text,
    }
