"""Billing, licence and admin console (M6).

Plan catalogue (``plans``), subscription/metering/invoice/licence
service (``service``) and tenant + platform-admin routes (``routes``).
ORM models live additively in ``app.models`` so ``create_all`` and the
RLS tenant-table registry cover them like every other tenant table.
"""
from .plans import METRICS, PLANS, get_plan, list_plans  # noqa: F401
from .service import (  # noqa: F401
    check_quota,
    create_invoice,
    get_or_create_subscription,
    issue_licence,
    record_usage,
    revoke_licence,
    usage_summary,
    validate_licence,
)
