"""Per-flow run observability for real-estate / presales flows (2F).

Every flow run through the routes' ``_call`` choke points (and any other
caller of :func:`observed_flow`) produces all three signals:

* one structured JSON log line (``agentos.flow``, codes only -- never
  payload values, phone numbers or message text);
* metrics on the shared registry: ``flow_runs_total{flow,outcome}``,
  ``flow_run_duration_seconds{flow}`` and, on failure,
  ``flow_failures_total{flow}``. Labels are flow names and outcome only:
  no tenant/user ids, so the snapshot cannot leak across tenants;
* on failure, a queued alert: the ``flow_failure`` rule (threshold 1)
  fires into the alert engine's sinks and recent list, visible at
  ``GET /api/ops/alerts``. "Queued" is honest: delivery is the sink's
  job (log by default, webhook only when a poster is injected) -- this
  module never sends anything itself.

Recent runs are also kept in a bounded in-process ring so failures are
visible as an API view-model (``GET /api/ops/flow-runs``) with an honest
empty state instead of a fabricated all-green. Per-process, like the
metrics registry; durable history stays in AuditEvent rows.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from contextlib import contextmanager
from typing import Iterator, Optional

from . import alerts as alerts_mod
from . import metrics as metrics_mod
from .logging_ext import redact_pii

logger = logging.getLogger("agentos.flow")

MAX_RECENT = 200
_recent: deque = deque(maxlen=MAX_RECENT)
_lock = threading.Lock()


def flow_name(fn) -> str:
    """Stable low-cardinality flow label for a service callable."""
    module = getattr(fn, "__module__", "") or ""
    if module.startswith("app."):
        module = module[len("app."):]
    name = getattr(fn, "__name__", "flow")
    return "%s.%s" % (module, name) if module else name


def record_flow_run(flow: str, outcome: str, duration_ms: float = 0.0,
                    error_code: str = "") -> dict:
    """Log + metric one finished flow run; queue an alert on failure."""
    entry = {
        "flow": str(flow)[:160],
        "outcome": outcome,
        "duration_ms": round(float(duration_ms), 2),
        "error_code": str(error_code)[:80],
        "at": time.time(),
    }
    with _lock:
        _recent.append(entry)
    metrics_mod.REGISTRY.inc(
        "flow_runs_total", {"flow": entry["flow"], "outcome": outcome})
    metrics_mod.REGISTRY.observe(
        "flow_run_duration_seconds", entry["duration_ms"] / 1000.0,
        {"flow": entry["flow"]})
    if outcome == "failure":
        metrics_mod.REGISTRY.inc(
            "flow_failures_total", {"flow": entry["flow"]})
        try:
            alerts_mod.ENGINE.record(
                "flow_failure", key=entry["flow"],
                detail={"flow": entry["flow"],
                        "error_code": entry["error_code"]})
        except Exception:  # noqa: BLE001 - alerting must not break flows
            logger.exception("flow failure alert queueing failed")
    logger.info(json.dumps(redact_pii(
        {"event": "flow_run", **entry}), ensure_ascii=False, default=str))
    return entry


@contextmanager
def observed_flow(flow: str) -> Iterator[None]:
    """Time a flow; record success, or failure + queued alert, then
    re-raise the original exception unchanged (honest failure state)."""
    started = time.perf_counter()
    try:
        yield
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        code = ("http_%s" % status) if status else type(exc).__name__
        record_flow_run(flow, "failure",
                        (time.perf_counter() - started) * 1000.0,
                        error_code=code)
        raise
    record_flow_run(flow, "success",
                    (time.perf_counter() - started) * 1000.0)


def recent_flow_runs(limit: int = 50,
                     outcome: Optional[str] = None) -> dict:
    """View-model for GET /api/ops/flow-runs (newest first)."""
    with _lock:
        runs = list(_recent)
    if outcome is not None:
        runs = [run for run in runs if run["outcome"] == outcome]
    total = len(runs)
    runs = runs[-max(1, limit):][::-1]
    return {"runs": runs, "total": total,
            "empty_reason": None if total else "no_flow_runs_recorded"}


def reset_flow_runs() -> None:
    with _lock:
        _recent.clear()


__all__ = ["flow_name", "observed_flow", "recent_flow_runs",
           "record_flow_run", "reset_flow_runs"]
