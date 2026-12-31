"""Plan-aware per-tenant API rate limits (M7).

Builds on the existing limiter instead of duplicating it: counting,
the fixed window, 429 + Retry-After and fail-open-on-store-error all
stay in ``app.observability.HardeningMiddleware`` /
``app.auth_store`` (M-PROD-13, DB-backed, shared across instances).
This module only answers one question for that middleware: *what is
this tenant's per-window limit?*

Resolution order for a tenant:

1. An explicit plan assignment — a ``tenant_plans`` row
   (:func:`set_tenant_plan`) or ``TENANT_PLANS=12:free,13:pro`` in env.
   The plan's limit comes from ``RATE_LIMIT_PLAN_<PLAN>_PER_WINDOW``
   if set, else :data:`PLAN_LIMITS`.
2. No assignment → ``None``, and the middleware keeps today's flat
   ``RATE_LIMIT_TENANT_PER_WINDOW``. Existing deployments see zero
   behaviour change until a plan is assigned.

Tenant isolation is unchanged: the bucket key is still the tenant
resolved from the authenticated user's memberships (a forged
``X-Tenant-Id`` never spends another tenant's budget), so one tenant
hitting its plan limit cannot throttle another. A limit of 0 means
unlimited for that plan (enterprise), matching ``RateLimiter.check``.
Plan lookups are cached briefly (60s) and fail open to the flat limit
on any store error, same philosophy as the counter store.
"""
import logging
import os
import threading
import time
from datetime import datetime, timezone

from sqlalchemy import ForeignKey, Integer, String, DateTime, select
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base, SessionLocal, register_tenant_models

logger = logging.getLogger("agentos.dataprotection.ratelimit")

# Requests per RATE_LIMIT_WINDOW_SECONDS (default 60s). Generous on
# purpose, like the flat defaults: stop abuse loops, not dashboards.
PLAN_LIMITS = {
    "free": 600,
    "starter": 3000,
    "standard": 10000,
    "pro": 30000,
    "enterprise": 0,  # 0 = unlimited
}
DEFAULT_PLAN = "standard"


class TenantPlan(Base):
    """One plan assignment per tenant (absent row = flat limit)."""

    __tablename__ = "tenant_plans"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id"), unique=True, index=True)
    plan: Mapped[str] = mapped_column(String(32), default=DEFAULT_PLAN)
    # Per-tenant override; NULL = use the plan's limit.
    limit_per_window: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc))


register_tenant_models((TenantPlan,))


def plan_limit(plan: str, environ=None):
    """Per-window limit for *plan*, env-overridable; None if unknown."""
    env = os.environ if environ is None else environ
    key = (plan or "").strip().lower()
    raw = env.get("RATE_LIMIT_PLAN_%s_PER_WINDOW" % key.upper())
    if raw is not None and raw.strip() != "":
        try:
            value = int(raw)
        except ValueError:
            value = -1
        if value >= 0:
            return value
    return PLAN_LIMITS.get(key)


def _env_plan_assignments(environ=None) -> dict:
    env = os.environ if environ is None else environ
    assignments = {}
    for part in env.get("TENANT_PLANS", "").split(","):
        tenant, _, plan = part.partition(":")
        if tenant.strip().isdigit() and plan.strip():
            assignments[int(tenant.strip())] = plan.strip().lower()
    return assignments


def set_tenant_plan(db, tenant_id: int, plan: str,
                    limit_per_window: int = None) -> TenantPlan:
    """Assign (or update) a tenant's plan. Caller commits."""
    key = (plan or "").strip().lower()
    if key not in PLAN_LIMITS:
        raise ValueError("unknown plan %r (known: %s)"
                         % (plan, ", ".join(sorted(PLAN_LIMITS))))
    if limit_per_window is not None and limit_per_window < 0:
        raise ValueError("limit_per_window must be >= 0 (0 = unlimited)")
    row = db.scalar(select(TenantPlan).where(
        TenantPlan.tenant_id == tenant_id))
    if row is None:
        row = TenantPlan(tenant_id=tenant_id, plan=key,
                         limit_per_window=limit_per_window)
        db.add(row)
    else:
        row.plan = key
        row.limit_per_window = limit_per_window
    db.flush()
    _cache.invalidate(tenant_id)
    return row


class _PlanCache:
    def __init__(self, ttl: float = 60.0) -> None:
        self._ttl = ttl
        self._lock = threading.Lock()
        self._entries: dict = {}

    def get(self, tenant_id: int):
        with self._lock:
            hit = self._entries.get(tenant_id)
            if hit and hit[1] > time.monotonic():
                return hit[0]
        return _MISS

    def put(self, tenant_id: int, value) -> None:
        with self._lock:
            self._entries[tenant_id] = (value, time.monotonic() + self._ttl)

    def invalidate(self, tenant_id: int = None) -> None:
        with self._lock:
            if tenant_id is None:
                self._entries.clear()
            else:
                self._entries.pop(tenant_id, None)


class _Miss:
    pass


_MISS = _Miss()
_cache = _PlanCache()


def tenant_plan_limit(tenant_id: int, session_factory=None,
                      environ=None):
    """Plan limit for *tenant_id*, or None to keep the flat limit.

    Fails open (None) on any store error: a broken plan lookup must
    not take the API down or silently tighten limits.
    """
    if tenant_id is None:
        return None
    # The cache is keyed by tenant only, so it is only valid for the
    # default store/environment. Explicit session_factory/environ
    # (tests, alternate stores) must bypass it, otherwise a value
    # cached from another store leaks across (order-dependent bug).
    use_cache = session_factory is None and environ is None
    if use_cache:
        cached = _cache.get(tenant_id)
        if cached is not _MISS:
            return cached
    result = None
    try:
        factory = session_factory if session_factory is not None else SessionLocal
        with factory() as db:
            row = db.scalar(select(TenantPlan).where(
                TenantPlan.tenant_id == tenant_id))
        if row is not None:
            result = (row.limit_per_window if row.limit_per_window is not None
                      else plan_limit(row.plan, environ))
        else:
            assigned = _env_plan_assignments(environ).get(tenant_id)
            if assigned:
                result = plan_limit(assigned, environ)
    except Exception:  # noqa: BLE001 - fail open, see docstring
        logger.warning("tenant plan lookup failed; using flat limit",
                       exc_info=True)
        return None
    if use_cache:
        _cache.put(tenant_id, result)
    return result
