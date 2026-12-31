"""In-process metrics registry: counters, gauges, histograms.

No new dependency (prometheus_client is not installed): snapshot() is a
plain JSON-able dict served by GET /api/ops/metrics. Labels are kept
low-cardinality by callers (method/status-class, never tenant/user ids,
so the snapshot cannot leak one tenant's activity to another). Thread
safe; per-process (each worker reports its own numbers).
"""
import threading
import time

DEFAULT_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5,
                   5.0, 10.0)


def _key(name, labels):
    return (name, tuple(sorted((str(k), str(v))
                               for k, v in (labels or {}).items())))


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict = {}
        self._gauges: dict = {}
        self._histograms: dict = {}
        self._started = time.time()

    def inc(self, name: str, labels=None, amount: float = 1.0) -> float:
        with self._lock:
            key = _key(name, labels)
            self._counters[key] = self._counters.get(key, 0.0) + amount
            return self._counters[key]

    def set_gauge(self, name: str, value: float, labels=None) -> None:
        with self._lock:
            self._gauges[_key(name, labels)] = float(value)

    def observe(self, name: str, value: float, labels=None,
                buckets=DEFAULT_BUCKETS) -> None:
        with self._lock:
            key = _key(name, labels)
            hist = self._histograms.get(key)
            if hist is None:
                hist = {"buckets": list(buckets),
                        "counts": [0] * (len(buckets) + 1),
                        "sum": 0.0, "count": 0}
                self._histograms[key] = hist
            hist["sum"] += float(value)
            hist["count"] += 1
            for i, bound in enumerate(hist["buckets"]):
                if value <= bound:
                    hist["counts"][i] += 1
                    break
            else:
                hist["counts"][-1] += 1

    def snapshot(self) -> dict:
        with self._lock:
            def rows(store):
                return [{"name": name, "labels": dict(labels), "value": val}
                        for (name, labels), val in sorted(store.items())]

            histograms = []
            for (name, labels), hist in sorted(self._histograms.items()):
                cumulative, running = [], 0
                for bound, count in zip(hist["buckets"], hist["counts"]):
                    running += count
                    cumulative.append({"le": bound, "count": running})
                running += hist["counts"][-1]
                cumulative.append({"le": "+Inf", "count": running})
                histograms.append({
                    "name": name, "labels": dict(labels),
                    "count": hist["count"], "sum": round(hist["sum"], 6),
                    "buckets": cumulative})
            return {
                "uptime_seconds": round(time.time() - self._started, 3),
                "counters": rows(self._counters),
                "gauges": rows(self._gauges),
                "histograms": histograms,
            }

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._gauges.clear()
            self._histograms.clear()
            self._started = time.time()


REGISTRY = MetricsRegistry()


def record_http(method: str, status: int, duration_seconds: float) -> None:
    """App-level HTTP metrics; status class only (low cardinality)."""
    labels = {"method": (method or "").upper() or "?",
              "status_class": "%dxx" % (status // 100)}
    REGISTRY.inc("http_requests_total", labels)
    REGISTRY.observe("http_request_duration_seconds", duration_seconds,
                     {"method": labels["method"]})
    if status >= 500:
        REGISTRY.inc("http_errors_total", labels)
