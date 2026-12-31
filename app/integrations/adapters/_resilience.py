"""Bounded retries for adapter HTTP calls.

A retry repeats a request the provider may already have acted on, so the rule
is narrow on purpose: only reads (GET/HEAD/OPTIONS/PUT) and only calls that
carry a provider-supported idempotency key may be repeated. A POST without one
- a call, a message, a payment - is attempted exactly once.

Every knob is configuration, read per call so an operator can change it without
a code change, and every value is clamped: an absurd environment value must not
turn one adapter call into an unbounded loop.
"""
from __future__ import annotations

import os
import random
import time
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

# Methods the HTTP specification defines as safe to repeat.
RETRYABLE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "PUT"})

# Statuses that describe a provider that is busy or briefly unavailable, plus
# the rate limit. Anything else - a redirect, an auth failure, a bad request -
# will answer the same way again, so it is returned to the caller at once.
RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BASE_DELAY = 0.5
DEFAULT_MAX_DELAY = 8.0
DEFAULT_MAX_RETRY_AFTER = 60.0

_ATTEMPTS: ContextVar[int] = ContextVar("adapter_attempts", default=1)


def attempts_used() -> int:
    """How many attempts the current adapter call needed (1 when not retrying)."""
    return _ATTEMPTS.get()


def record_attempts(count: int) -> None:
    _ATTEMPTS.set(count)


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    base_delay: float = DEFAULT_BASE_DELAY
    max_delay: float = DEFAULT_MAX_DELAY
    max_retry_after: float = DEFAULT_MAX_RETRY_AFTER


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


def policy_from_env() -> RetryPolicy:
    return RetryPolicy(
        max_attempts=int(_env_number("ADAPTER_RETRY_MAX_ATTEMPTS", DEFAULT_MAX_ATTEMPTS, 1, 5)),
        base_delay=_env_number("ADAPTER_RETRY_BASE_SECONDS", DEFAULT_BASE_DELAY, 0.0, 30.0),
        max_delay=_env_number("ADAPTER_RETRY_MAX_SECONDS", DEFAULT_MAX_DELAY, 0.0, 120.0),
        max_retry_after=_env_number(
            "ADAPTER_RETRY_AFTER_MAX_SECONDS", DEFAULT_MAX_RETRY_AFTER, 0.0, 300.0
        ),
    )


def attempt_budget(retryable: bool, policy: RetryPolicy) -> int:
    """Total attempts allowed for one call. Non-repeatable calls get exactly one."""
    return policy.max_attempts if retryable else 1


def backoff_delay(attempt: int, policy: RetryPolicy, rand: Any = random.uniform) -> float:
    """Exponential backoff with a little jitter, never above the configured cap.

    ``attempt`` is the attempt that just failed, so the first retry waits
    ``base_delay`` and each later one doubles it.
    """
    if policy.base_delay <= 0:
        return 0.0
    delay = min(policy.base_delay * (2 ** max(0, attempt - 1)), policy.max_delay)
    if delay <= 0:
        return 0.0
    return delay + rand(0.0, delay * 0.25)


def retry_after_seconds(response: Any, policy: RetryPolicy) -> float | None:
    """Provider-requested wait from ``Retry-After``, in seconds, or None.

    Accepts both forms RFC 9110 allows: a delay in seconds and an HTTP date.
    The result is clamped, so a provider asking for an hour cannot hold an
    adapter call open.
    """
    headers = getattr(response, "headers", None)
    raw = headers.get("Retry-After") if headers is not None else None
    if not isinstance(raw, str) or not raw.strip():
        return None
    raw = raw.strip()
    if raw.isdigit():
        seconds = float(raw)
    else:
        try:
            when = parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            return None
        if when is None:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        seconds = (when - datetime.now(timezone.utc)).total_seconds()
    if seconds != seconds:  # NaN
        return None
    return max(0.0, min(seconds, policy.max_retry_after))


def sleep(seconds: float) -> None:
    """Single seam between the retry loop and the clock; tests replace it."""
    if seconds > 0:
        time.sleep(seconds)
