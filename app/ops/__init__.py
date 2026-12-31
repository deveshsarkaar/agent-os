"""App-level observability & ops (M5): JSON logs, metrics, alerts,
daily ops digest, audit export. Adapter-level events live in PR #140
(feat/adapter-observability) and are deliberately not duplicated here.
"""
from .alerts import ENGINE, AlertEngine, AlertRule
from .audit_export import query_audit, to_csv
from .digest import build_ops_digest
from .logging_ext import (JsonFormatter, bind_context, clear_context,
                          configure_json_logging, redact_pii)
from .metrics import REGISTRY, MetricsRegistry

__all__ = [
    "ENGINE", "REGISTRY", "AlertEngine", "AlertRule", "JsonFormatter",
    "MetricsRegistry", "bind_context", "build_ops_digest",
    "clear_context", "configure_json_logging", "query_audit",
    "redact_pii", "to_csv",
]
