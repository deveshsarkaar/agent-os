"""Aaj ka digest: leads, runs, approvals — tenant scoped, Hinglish text ke saath.

Conversions honestly 0 rehte hain: Lead model me koi status/converted/won
field nahi hai aur WorkflowRun me bhi conversion outcome store nahi hota,
isliye number invent karne ke bajaye note ke saath 0 dikhaya jata hai.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import Base, engine
from ..leads import Lead
from ..models import Approval, WorkflowRun

CONVERSIONS_NOTE = (
    "Conversions abhi count nahi hote: lead me status/converted/won field "
    "nahi hai aur run me conversion outcome store nahi hota, "
    "isliye conversions 0 dikhaya hai."
)


def _count_today(db: Session, model: Any, tenant_id: int,
                 start: datetime, end: datetime) -> int:
    return int(db.scalar(
        select(func.count()).select_from(model).where(
            model.tenant_id == tenant_id,
            model.created_at >= start,
            model.created_at < end)) or 0)


def build_digest(db: Session, tenant_id: int) -> Dict[str, Any]:
    Base.metadata.create_all(bind=engine, tables=[Lead.__table__])
    today = datetime.now(timezone.utc).date()
    start = datetime.combine(today, time.min, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    leads_today = _count_today(db, Lead, tenant_id, start, end)
    runs_today = _count_today(db, WorkflowRun, tenant_id, start, end)
    approvals_created_today = _count_today(db, Approval, tenant_id, start, end)
    # Pending = abhi decision baaki hai, chahe approval kabhi bhi bana ho;
    # ye aaj-bane approvals se alag number hai.
    approvals_pending = int(db.scalar(
        select(func.count()).select_from(Approval).where(
            Approval.tenant_id == tenant_id,
            Approval.status == "pending")) or 0)
    text = (
        "Aaj (%s) %d naye leads aaye aur %d workflow runs chale. "
        "Aaj %d approvals bane, aur abhi kul %d approvals pending hain "
        "jinpar decision lena baaki hai. %s"
        % (today.isoformat(), leads_today, runs_today,
           approvals_created_today, approvals_pending, CONVERSIONS_NOTE))
    return {
        "tenant_id": tenant_id,
        "date": today.isoformat(),
        "leads_today": leads_today,
        "runs_today": runs_today,
        "approvals_created_today": approvals_created_today,
        "approvals_pending": approvals_pending,
        "conversions_today": 0,
        "conversions_note": CONVERSIONS_NOTE,
        "text": text,
    }
