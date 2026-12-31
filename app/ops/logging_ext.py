"""App-level structured JSON logging with correlation + redaction.

Complements app.observability (the ASGI access log): any module can log
through a stdlib logger fitted with JsonFormatter and get one JSON object
per line carrying ts/level/logger/message plus the request_id/tenant_id
bound for the current task (contextvars, so concurrent requests never
mix). Secrets are redacted via app.observability.redact; PII keys
(email/phone/aadhaar/pan/...) and email/phone-shaped strings are
redacted here too. Adapter-level events are out of scope (PR #140).
"""
import contextvars
import json
import logging
import re
from datetime import datetime, timezone

from ..observability import redact as _redact_secrets

_request_id: contextvars.ContextVar = contextvars.ContextVar(
    "ops_request_id", default=None)
_tenant_id: contextvars.ContextVar = contextvars.ContextVar(
    "ops_tenant_id", default=None)

_PII_KEY_RE = re.compile(
    r"(e-?mail|phone|mobile|whatsapp|aadha+r|pan(_?card|_?number)?|"
    r"passport|date_of_birth|\bdob\b|address|otp)", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# Indian mobile / generic long digit runs (10-15 digits, optional +91).
_PHONE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")

REDACTED = "[redacted]"


def bind_context(request_id=None, tenant_id=None):
    """Bind correlation ids for this task; returns tokens for reset."""
    tokens = []
    if request_id is not None:
        tokens.append((_request_id, _request_id.set(str(request_id))))
    if tenant_id is not None:
        tokens.append((_tenant_id, _tenant_id.set(tenant_id)))
    return tokens


def clear_context(tokens=None) -> None:
    if tokens:
        for var, token in reversed(tokens):
            var.reset(token)
    else:
        _request_id.set(None)
        _tenant_id.set(None)


def current_context() -> dict:
    return {"request_id": _request_id.get(), "tenant_id": _tenant_id.get()}


def redact_pii(value):
    """Deep-copy with secret + PII keys/values replaced; never mutates."""
    value = _redact_secrets(value)
    if isinstance(value, dict):
        return {key: (REDACTED if _PII_KEY_RE.search(str(key))
                      else redact_pii(item))
                for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_pii(item) for item in value]
    if isinstance(value, str):
        value = _EMAIL_RE.sub(REDACTED, value)
        return _PHONE_RE.sub(REDACTED, value)
    return value


# Stdlib LogRecord attributes that are not caller-supplied extras.
_RESERVED = frozenset(logging.LogRecord(
    "", 0, "", 0, "", (), None).__dict__) | {"message", "asctime", "taskName"}


class JsonFormatter(logging.Formatter):
    """One redacted JSON object per log record."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(
                record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        ctx = current_context()
        if ctx["request_id"] is not None:
            payload["request_id"] = ctx["request_id"]
        if ctx["tenant_id"] is not None:
            payload["tenant_id"] = ctx["tenant_id"]
        extras = {key: val for key, val in record.__dict__.items()
                  if key not in _RESERVED and not key.startswith("_")}
        if extras:
            payload["fields"] = extras
        if record.exc_info and record.exc_info[0] is not None:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(redact_pii(payload), ensure_ascii=False,
                          default=str)


def configure_json_logging(logger_name: str = "agentos",
                           level: int = logging.INFO) -> logging.Logger:
    """Attach a JsonFormatter stream handler once (idempotent)."""
    logger = logging.getLogger(logger_name)
    if not any(getattr(h, "_ops_json", False) for h in logger.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        handler._ops_json = True  # type: ignore[attr-defined]
        logger.addHandler(handler)
    logger.setLevel(level)
    return logger
