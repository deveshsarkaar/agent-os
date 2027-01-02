"""Error alert rules: threshold over a sliding window, with cooldown.

An AlertEngine counts events per (rule, key) inside the rule's window;
crossing the threshold fires one alert to every sink, then the same
(rule, key) is muted for the cooldown (dedupe). Sinks are an interface:
LogSink writes a structured log line; WebhookStubSink records payloads
and only POSTs when a poster callable is injected (no network by
default, no webhook URL/secret is ever logged). Payloads are redacted.
"""
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from .logging_ext import redact_pii

logger = logging.getLogger("agentos.ops.alerts")


@dataclass(frozen=True)
class AlertRule:
    name: str
    threshold: int = 5
    window_seconds: float = 300.0
    cooldown_seconds: float = 900.0
    severity: str = "warning"

    def __post_init__(self):
        if self.threshold < 1 or self.window_seconds <= 0 \
                or self.cooldown_seconds < 0:
            raise ValueError("invalid alert rule: %r" % (self,))


@dataclass
class Alert:
    rule: str
    key: str
    severity: str
    count: int
    window_seconds: float
    fired_at: float
    detail: dict = field(default_factory=dict)

    def payload(self) -> dict:
        return redact_pii({
            "event": "alert_fired", "rule": self.rule, "key": self.key,
            "severity": self.severity, "count": self.count,
            "window_seconds": self.window_seconds,
            "fired_at": self.fired_at, "detail": self.detail})


class LogSink:
    def send(self, alert: Alert) -> None:
        logger.warning("alert %s", alert.rule, extra={"alert": alert.payload()})


class WebhookStubSink:
    """Records payloads; POSTs only via an injected poster(url, payload).

    Production wiring (real URL from env/secret store, retries) is the
    deployer's job; this stub never invents an endpoint.
    """

    def __init__(self, url: str = "", poster=None) -> None:
        self.url = url
        self.poster = poster
        self.sent: list = []

    def send(self, alert: Alert) -> None:
        payload = alert.payload()
        self.sent.append(payload)
        if self.url and self.poster is not None:
            self.poster(self.url, payload)


DEFAULT_RULES = (
    AlertRule("http_5xx_burst", threshold=5, window_seconds=300,
              cooldown_seconds=900, severity="critical"),
    AlertRule("task_failure_burst", threshold=5, window_seconds=600,
              cooldown_seconds=1800, severity="warning"),
    # 2F: every real-estate/presales flow failure queues one alert
    # (threshold 1, no cooldown mute); sinks decide delivery.
    AlertRule("flow_failure", threshold=1, window_seconds=300,
              cooldown_seconds=0, severity="warning"),
)


class AlertEngine:
    def __init__(self, rules=DEFAULT_RULES, sinks=None) -> None:
        self.rules = {rule.name: rule for rule in rules}
        self.sinks = list(sinks) if sinks is not None else [LogSink()]
        self._lock = threading.Lock()
        self._events: dict = {}       # (rule, key) -> deque[timestamps]
        self._muted_until: dict = {}  # (rule, key) -> epoch
        self.fired: list = []         # recent Alert objects (bounded)

    def record(self, rule_name: str, key: str = "app", detail=None,
               now: float = None):
        """Count one event; return the Alert if it fired, else None."""
        rule = self.rules.get(rule_name)
        if rule is None:
            raise KeyError("unknown alert rule: %s" % rule_name)
        now = time.time() if now is None else now
        bucket_key = (rule_name, str(key))
        with self._lock:
            events = self._events.setdefault(bucket_key, deque())
            events.append(now)
            cutoff = now - rule.window_seconds
            while events and events[0] < cutoff:
                events.popleft()
            if len(events) < rule.threshold:
                return None
            if now < self._muted_until.get(bucket_key, 0):
                return None  # dedupe: inside cooldown
            self._muted_until[bucket_key] = now + rule.cooldown_seconds
            alert = Alert(rule=rule_name, key=str(key),
                          severity=rule.severity, count=len(events),
                          window_seconds=rule.window_seconds, fired_at=now,
                          detail=dict(detail or {}))
            self.fired.append(alert)
            del self.fired[:-100]
        for sink in self.sinks:
            try:
                sink.send(alert)
            except Exception:  # noqa: BLE001 - a sink must not break callers
                logger.exception("alert sink failed")
        return alert

    def recent(self, limit: int = 20) -> list:
        with self._lock:
            return [alert.payload() for alert in self.fired[-limit:]][::-1]

    def reset(self) -> None:
        with self._lock:
            self._events.clear()
            self._muted_until.clear()
            self.fired.clear()


ENGINE = AlertEngine()


def record_http_error(status: int, path: str = ""):
    if status >= 500:
        return ENGINE.record("http_5xx_burst", key="app",
                             detail={"status": status, "path": path})
    return None
