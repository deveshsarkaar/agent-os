"""Plan catalogue (M6): free / pro / enterprise.

Static catalogue, no DB rows: prices are integer minor units (paise,
INR) per month, tax exclusive. A limit of ``None`` means unlimited.
Metric names match the budget resources (leads/runs/messages) plus
``api_calls``; ``seats`` is a licence/subscription dimension, not a
metered metric.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

METRICS = ("leads", "runs", "messages", "api_calls")

PLANS: Dict[str, Dict[str, Any]] = {
    "free": {
        "key": "free", "name": "Free", "price_minor": 0, "currency": "INR",
        "interval": "month", "seats": 1,
        "limits": {"leads": 100, "runs": 50, "messages": 200,
                   "api_calls": 1000},
    },
    "pro": {
        "key": "pro", "name": "Pro", "price_minor": 499900,
        "currency": "INR", "interval": "month", "seats": 10,
        "limits": {"leads": 5000, "runs": 2000, "messages": 10000,
                   "api_calls": 100000},
    },
    "enterprise": {
        "key": "enterprise", "name": "Enterprise", "price_minor": 2499900,
        "currency": "INR", "interval": "month", "seats": 100,
        "limits": {"leads": None, "runs": None, "messages": None,
                   "api_calls": None},
    },
}

DEFAULT_PLAN = "free"
# 18% GST, in basis points; invoice default, overridable per invoice.
DEFAULT_TAX_RATE_BPS = 1800


def get_plan(plan_key: str) -> Optional[Dict[str, Any]]:
    return PLANS.get((plan_key or "").strip().lower())


def plan_payload(plan: Dict[str, Any]) -> Dict[str, Any]:
    return {"key": plan["key"], "name": plan["name"],
            "price_minor": plan["price_minor"], "currency": plan["currency"],
            "interval": plan["interval"], "seats": plan["seats"],
            "limits": dict(plan["limits"])}


def list_plans() -> list:
    return [plan_payload(PLANS[key]) for key in ("free", "pro", "enterprise")]
