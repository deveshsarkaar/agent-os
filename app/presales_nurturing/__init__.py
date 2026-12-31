"""Presales nurturing, cold outreach and lead recycling (P2 items 3+5+6).

90-day call/WhatsApp/email cadence until a visit is booked, old-database
cold outreach gated on a fresh reason to talk, and lost/no-response
lead recycling matched to new launches.  Everything is queued and
approval-gated; nothing here sends, calls, or contacts a customer.
See docs/PRESALES_NURTURING_RECYCLING.md.
"""
from .planner import (
    CADENCE,
    CADENCE_DAYS,
    COLD_HOOKS,
    build_cold_campaign,
    build_presales_graph,
    build_recycling_pool,
    plan_nurturing,
    stop_reason,
)

__all__ = [
    "CADENCE",
    "CADENCE_DAYS",
    "COLD_HOOKS",
    "build_cold_campaign",
    "build_presales_graph",
    "build_recycling_pool",
    "plan_nurturing",
    "stop_reason",
]
