"""Pack KPI aliases for the business strip (M-PROD-10).

Pack KPI keys are vertical-specific (``appointments_booked``,
``no_show_rate`` ...), while the dashboard business strip reads
``leads_total`` / ``revenue_amount``. This module maps between them
honestly: alias values are counted from the tenant's own DB rows, and a
metric with no recorded source is ``None`` -- never 0, never invented.
Original pack keys are always kept alongside the aliases.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..leads import Lead

# Pack KPI key -> business-strip / shared alias key. The alias value is
# the same recorded number under the shared name; it is only added when
# the pack key itself carries a recorded (non-None) value, except
# leads_total/revenue_amount which are counted directly below.
KPI_ALIASES = {
    "leads_new": "leads_total",
    "pending_approvals": "approvals_waiting",
    "approval_pending": "approvals_waiting",
    "approvals_waiting": "pending_approvals",
    "cost_per_lead": "cpl",
    "cpl": "cost_per_lead",
    "visits_booked": "appointments_booked",
}


def business_strip(db: Session,
                   tenant_id: Optional[int]) -> Dict[str, Any]:
    """leads_total / revenue_amount counted from the tenant's rows.

    ``leads_total`` is a real count (0 only when the tenant truly has
    no leads). ``revenue_amount`` is the summed budget of won leads,
    ``None`` when no won lead carries a budget. No tenant (unseeded
    pack outside demo mode) means both are unknown: ``None``.
    """
    if tenant_id is None:
        return {"leads_total": None, "revenue_amount": None,
                "revenue_currency": "INR",
                "revenue_label": "Revenue (won deals)"}
    leads_total = int(db.scalar(
        select(func.count()).select_from(Lead)
        .where(Lead.tenant_id == tenant_id)) or 0)
    won = [lead.budget for lead in db.scalars(select(Lead).where(
        Lead.tenant_id == tenant_id, Lead.status == "won")).all()
        if lead.budget]
    return {"leads_total": leads_total,
            "revenue_amount": float(sum(won)) if won else None,
            "revenue_currency": "INR",
            "revenue_label": "Revenue (won deals)"}


def with_kpi_aliases(kpis: Dict[str, Any],
                     strip: Dict[str, Any]) -> Dict[str, Any]:
    """Original pack KPIs plus business-strip aliases (honest values)."""
    out = dict(kpis)
    for source, alias in KPI_ALIASES.items():
        if alias not in out and out.get(source) is not None:
            out[alias] = out[source]
    # The strip keys always exist so the UI never falls back to another
    # pack's numbers; untracked revenue stays None.
    out["leads_total"] = strip["leads_total"]
    out["revenue_amount"] = strip["revenue_amount"]
    return out
