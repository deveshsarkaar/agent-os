"""Per-tenant request quota shared by every adapter.

Adapters call provider APIs on behalf of one tenant. Without a shared limit a
single tenant can spend the account's whole provider quota, trip a provider's
abuse controls, and make every other tenant's calls fail. So each adapter call
passes through one sliding-window limiter keyed by ``(tenant, adapter)``.

The tenant comes from :func:`tenant_scope`, which a caller sets around the work
it does for a tenant. A call made outside any scope lands in one shared
"unscoped" bucket, so code that forgets to scope still cannot run unbounded.

Every knob is configuration and every value is clamped: an absurd environment
value must not disable the limiter, and a tiny one must not make every call
fail. The limiter is in-process, so it bounds what this worker sends to a
provider; a multi-worker deployment still needs a provider-side limit.
"""
from __future__ import annotations

import os
import threading
import time
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Iterator

UNSCOPED_TENANT = "unscoped"

DEFAULT_WINDOW_SECONDS = 60.0
DEFAULT_REQUESTS_PER_WINDOW = 600

_TENANT: ContextVar[str] = ContextVar("adapter_tenant", default=UNSCOPED_TENANT)


def current_tenant() -> str:
    """The tenant this work is for, or the shared bucket when unscoped."""
    return _TENANT.get()


@contextmanager
def tenant_scope(tenant: object) -> Iterator[str]:
    """Attribute adapter calls made inside the block to ``tenant``."""
    label = str(tenant).strip() if tenant is not None else ""
    token = _TENANT.set(label or UNSCOPED_TENANT)
    try:
        yield _TENANT.get()
    finally:
        _TENANT.reset(token)


@dataclass(frozen=True)
class QuotaPolicy:
    enabled: bool = True
    window_seconds: float = DEFAULT_WINDOW_SECONDS
    requests: int = DEFAULT_REQUESTS_PER_WINDOW


@dataclass(frozen=True)
class QuotaDecision:
    allowed: bool
    retry_after: float = 0.0


def _env_number(name: str, default: float, minimum: float, maximum: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if value != value or value < minimum or value > maximum:  # NaN or out of range
        return default
    return value


def policy_from_env() -> QuotaPolicy:
    enabled = os.getenv("ADAPTER_QUOTA_ENABLED", "1").strip().lower()
    return QuotaPolicy(
        enabled=enabled not in {"0", "false", "no", "off"},
        window_seconds=_env_number(
            "ADAPTER_QUOTA_WINDOW_SECONDS", DEFAULT_WINDOW_SECONDS, 1.0, 3600.0
        ),
        requests=int(
            _env_number("ADAPTER_QUOTA_REQUESTS", DEFAULT_REQUESTS_PER_WINDOW, 1, 1_000_000)
        ),
    )


class Quota:
    """A sliding-window limiter with one window per (tenant, adapter)."""

    def __init__(self, clock: Any = time.monotonic) -> None:
        self._clock = clock
        self._windows: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, adapter_key: str, tenant: str | None = None) -> QuotaDecision:
        policy = policy_from_env()
        if not policy.enabled:
            return QuotaDecision(True)
        key = (tenant or current_tenant(), adapter_key)
        now = self._clock()
        with self._lock:
            window = self._windows.get(key)
            if window is None:
                window = self._windows[key] = deque()
            horizon = now - policy.window_seconds
            while window and window[0] <= horizon:
                window.popleft()
            if len(window) >= policy.requests:
                retry_after = max(0.0, window[0] + policy.window_seconds - now)
                return QuotaDecision(False, retry_after)
            window.append(now)
            return QuotaDecision(True)

    def reset(self) -> None:
        """Drop every window; tests and worker restarts use this."""
        with self._lock:
            self._windows.clear()


QUOTA = Quota()


def check(adapter_key: str, tenant: str | None = None) -> QuotaDecision:
    return QUOTA.check(adapter_key, tenant)


def reset() -> None:
    QUOTA.reset()
