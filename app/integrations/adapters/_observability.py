"""Redaction, structured adapter logs and a metrics hook.

An adapter log line answers four questions - which provider, which action, did
it work, how long did it take and how many attempts - and nothing else. It never
carries a URL, a request body, a provider response or a credential.

Redaction is the backstop for everything else: any string that leaves an adapter
through a log record or an error message is passed through :func:`redact_text`,
which masks both the shapes a token takes and every value the adapters have
actually read from the environment.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from collections import deque
from typing import Any, Callable, Iterable

LOGGER_NAME = "instinct.integrations.adapters"
REDACTED = "[redacted]"

# Below this length a "secret" is a word that would shred unrelated text
# without hiding anything. Registered values are real credentials, which are
# never this short.
MIN_SECRET_LENGTH = 8
MAX_REGISTERED_SECRETS = 512
RECENT_EVENT_LIMIT = 100

_logger = logging.getLogger(LOGGER_NAME)

_lock = threading.Lock()
_registered: dict[str, None] = {}
_recent: deque[dict] = deque(maxlen=RECENT_EVENT_LIMIT)

# Token shapes worth masking even when the value was never registered: a
# provider key echoed by a third party, a header pasted into a message, a key
# left in a URL by a caller.
_TOKEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{6,}"),
    re.compile(r"\bwhsec_[A-Za-z0-9]{6,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{10,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{8,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"\bEAA[A-Za-z0-9]{20,}"),
)
# Which environment variables hold a credential rather than configuration.
# Adapters keep settings such as a region or a calendar id in the same ``auth``
# tuple, and masking those would corrupt ordinary error messages ("must be
# singapore or mumbai") without hiding anything.
_SECRET_NAME = re.compile(
    r"(TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|ACCESS_KEY|PRIVATE_KEY|CREDENTIAL|SIGNING_KEY)",
    re.IGNORECASE,
)
_CREDENTIAL_PARAM = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?token|auth[_-]?token|token|secret|password|signature|sig)"
    r"=([^&\s\"']+)"
)


def register_secret(value: Any) -> None:
    """Remember a live credential so it is masked wherever it surfaces."""
    if not isinstance(value, str) or len(value) < MIN_SECRET_LENGTH:
        return
    with _lock:
        if value in _registered:
            return
        if len(_registered) >= MAX_REGISTERED_SECRETS:
            return
        _registered[value] = None


def is_secret_name(env_name: str) -> bool:
    """True when this environment variable holds a credential, not a setting."""
    return bool(_SECRET_NAME.search(env_name or ""))


def register_env_secrets(names: Iterable[str]) -> None:
    """Register whatever an adapter's credential variables currently hold."""
    for name in names:
        if is_secret_name(name):
            register_secret(os.getenv(name, ""))


def registered_secret_count() -> int:
    with _lock:
        return len(_registered)


def clear_registered_secrets() -> None:
    with _lock:
        _registered.clear()


def redact_text(text: str) -> str:
    """Mask registered credentials and token shapes in a string."""
    if not isinstance(text, str) or not text:
        return text
    result = text
    with _lock:
        values = sorted(_registered, key=len, reverse=True)
    for value in values:
        if value in result:
            result = result.replace(value, REDACTED)
    for pattern in _TOKEN_PATTERNS:
        result = pattern.sub(
            lambda match: f"{match.group(1)} {REDACTED}" if match.lastindex else REDACTED,
            result,
        )
    return _CREDENTIAL_PARAM.sub(lambda match: f"{match.group(1)}={REDACTED}", result)


_METRICS_HOOK: Callable[[dict], None] | None = None


def set_metrics_hook(hook: Callable[[dict], None] | None) -> None:
    """Install the sink that receives one dict per adapter call (None clears)."""
    global _METRICS_HOOK
    _METRICS_HOOK = hook


def recent_events(limit: int = RECENT_EVENT_LIMIT) -> list[dict]:
    """The most recent adapter events, oldest first."""
    with _lock:
        events = [dict(event) for event in _recent]
    return events[-limit:] if limit > 0 else []


def clear_recent_events() -> None:
    with _lock:
        _recent.clear()


def record_call(
    *, adapter: str, action: str, status: str, latency_ms: float,
    attempts: int = 1, error: BaseException | None = None,
) -> dict:
    """Emit one structured adapter event to the log, the ring and the hook.

    ``status`` is ``ok`` or ``error``. The event carries the adapter key, the
    action, the outcome, the wall time, the attempt count and - on failure - the
    exception class only. Never the message: a provider message can quote the
    request, and the request can carry a key.
    """
    event = {
        "adapter": str(adapter),
        "action": str(action),
        "status": str(status),
        "latency_ms": round(float(latency_ms), 1),
        "attempts": int(attempts),
    }
    if error is not None:
        event["error"] = type(error).__name__
    with _lock:
        _recent.append(dict(event))
    _logger.info(redact_text(json.dumps(event, sort_keys=True, separators=(",", ":"))))
    hook = _METRICS_HOOK
    if hook is not None:
        try:
            hook(dict(event))
        except Exception:  # a broken sink must never fail a provider call
            _logger.debug("adapter metrics hook failed")
    return event
