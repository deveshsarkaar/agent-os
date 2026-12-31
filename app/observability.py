"""Production hardening: rate limits, security headers, request ids, JSON logs.

One pure-ASGI middleware (not BaseHTTPMiddleware, so the SSE stream on
/api/events is never buffered) that, for every HTTP response:

* echoes a valid incoming X-Request-ID or generates one,
* adds security headers (including on error responses),
* rate-limits /api/ traffic per token and per tenant -> 429 + Retry-After,
* emits one structured JSON log line with secrets redacted.

Limits are env-configurable and read per request, so they can be tightened
without a code change. Defaults are generous on purpose: they stop abuse
loops, not normal dashboard/demo traffic.

    RATE_LIMIT_WINDOW_SECONDS        default 60
    RATE_LIMIT_TOKEN_PER_WINDOW      default 3000  (per bearer token / IP)
    RATE_LIMIT_TENANT_PER_WINDOW     default 10000 (per tenant / user / IP)
    RATE_LIMIT_EXPENSIVE_PER_WINDOW  default 60    (per tenant / IP, only
                                     POST agent ask/ask-stream +
                                     outreach send: provider quota)
    RATE_LIMIT_ENABLED               default 1 (0 disables, e.g. load tests)
    SECURITY_HSTS                    default auto (https / forwarded https)
    SECURITY_CSP                     override, or "off" to omit

Counters are database-backed (app.auth_store, M-PROD-13): they survive
restarts and are shared across instances on SQLite and Postgres. If the
counter store errors the limiter fails open (request allowed, warning
logged) so a store hiccup cannot take the API down. Raw tokens are never
stored or logged; buckets key on a truncated SHA-256 of the token.
"""
import hashlib
import json
import logging
import math
import os
import re
import threading
import time
import uuid

logger = logging.getLogger("agentos.http")

EXEMPT_PATHS = frozenset({"/healthz", "/readyz", "/api/health", "/api/ready"})

_EXPENSIVE_PATH_RE = re.compile(
    r"^(/api/agents/\d+/ask(/stream)?|/api/outreach/send)$")


def _is_expensive_path(path: str) -> bool:
    """Provider-spending POSTs: Gemini ask/TTS and outreach sends."""
    return bool(_EXPENSIVE_PATH_RE.match(path or ""))
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_SENSITIVE_KEY_RE = re.compile(
    r"(authorization|cookie|password|passwd|secret|token|api[_-]?key|"
    r"database_url|dsn|credential|private[_-]?key)", re.IGNORECASE)
_DSN_RE = re.compile(r"([a-z][a-z0-9+.-]*://)[^/@\s:]+:[^/@\s]+@", re.IGNORECASE)
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")
_QUERY_SECRET_RE = re.compile(
    r"(?i)\b(password|token|secret|api[_-]?key|access_token)=[^&\s]*")

# Conservative CSP: the dashboard pages use inline styles/scripts and
# same-origin assets, so a default-src policy would break them. These
# directives block framing/clickjacking, <base> hijack and plugins only.
DEFAULT_CSP = "frame-ancestors 'self'; base-uri 'self'; object-src 'none'"


def _env_int(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, "") or default)
    except ValueError:
        return default
    return value if value > 0 else default


def redact(value):
    """Deep-copy *value* with anything secret-looking replaced.

    Dict keys naming a credential lose their value entirely; strings have
    DSN passwords, bearer tokens and secret query params scrubbed.
    """
    if isinstance(value, dict):
        return {key: ("[redacted]" if _SENSITIVE_KEY_RE.search(str(key))
                      else redact(item)) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        value = _DSN_RE.sub(r"\1[redacted]@", value)
        value = _BEARER_RE.sub("Bearer [redacted]", value)
        return _QUERY_SECRET_RE.sub(r"\1=[redacted]", value)
    return value


def log_request(record: dict) -> None:
    """Emit one JSON log line; the record is redacted before it is written."""
    logger.info(json.dumps(redact(record), ensure_ascii=False, default=str))


class RateLimiter:
    """Fixed-window counter store, database-backed (app.auth_store).

    check() returns (allowed, retry_after_seconds). A limit of 0 or less
    means unlimited for that bucket. ``session_factory`` exists so tests
    can point two limiter instances at one database and prove the
    counters are shared; production uses the app SessionLocal.
    """

    def __init__(self, session_factory=None) -> None:
        self._session_factory = session_factory

    def check(self, key: str, limit: int, window: int, now: float = None):
        if limit <= 0:
            return True, 0
        now = time.time() if now is None else now
        window_start = math.floor(now / window) * window
        try:
            from .auth_store import increment_bucket

            count = increment_bucket(key, window_start, window, now,
                                     self._session_factory)
        except Exception:  # noqa: BLE001 - fail open, see module docstring
            logger.warning("rate-limit store failed; failing open",
                           exc_info=True)
            return True, 0
        if count > limit:
            return False, max(1, math.ceil(window_start + window - now))
        return True, 0

    def reset(self) -> None:
        from .auth_store import reset_buckets

        reset_buckets(self._session_factory)


def security_headers(scope) -> list:
    """(name, value) byte pairs added to every response, errors included."""
    headers = [
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"SAMEORIGIN"),
        (b"referrer-policy", b"strict-origin-when-cross-origin"),
        (b"permissions-policy",
         b"camera=(self), microphone=(self), geolocation=(), payment=()"),
    ]
    csp = os.getenv("SECURITY_CSP", DEFAULT_CSP).strip()
    if csp and csp.lower() != "off":
        headers.append((b"content-security-policy", csp.encode()))
    forwarded = dict(scope.get("headers") or []).get(b"x-forwarded-proto", b"")
    hsts = os.getenv("SECURITY_HSTS", "").strip().lower()
    if hsts in ("1", "true", "on") or (
            hsts not in ("0", "false", "off")
            and (scope.get("scheme") == "https"
                 or forwarded.decode("latin-1").split(",")[0].strip() == "https")):
        headers.append((b"strict-transport-security",
                        b"max-age=31536000; includeSubDomains"))
    return headers


def _header(scope, name: bytes) -> str:
    for key, value in scope.get("headers") or []:
        if key == name:
            return value.decode("latin-1")
    return ""


class _TenantCache:
    """user -> tenant bucket key, cached briefly to keep middleware cheap."""

    def __init__(self, ttl: float = 60.0) -> None:
        self._ttl = ttl
        self._lock = threading.Lock()
        self._cache: dict = {}

    def tenant_key(self, user_id, tenant_header: str) -> str:
        cache_key = (user_id, tenant_header)
        now = time.time()
        with self._lock:
            hit = self._cache.get(cache_key)
            if hit and hit[1] > now:
                return hit[0]
        key = self._resolve(user_id, tenant_header)
        with self._lock:
            self._cache[cache_key] = (key, now + self._ttl)
        return key

    @staticmethod
    def _resolve(user_id, tenant_header: str) -> str:
        # A forged X-Tenant-Id must not spend another tenant's budget, so
        # the header is honoured only for a tenant the user belongs to.
        try:
            from sqlalchemy import select

            from .db import SessionLocal
            from .models import Membership

            with SessionLocal() as db:
                if tenant_header.isdigit():
                    wanted = int(tenant_header)
                    member = db.scalar(select(Membership).where(
                        Membership.user_id == user_id,
                        Membership.tenant_id == wanted))
                    if member is not None:
                        return "tenant:%d" % wanted
                first = db.scalar(select(Membership.tenant_id).where(
                    Membership.user_id == user_id).order_by(Membership.id))
                if first is not None:
                    return "tenant:%d" % first
        except Exception:  # noqa: BLE001 - bucketing must never break traffic
            pass
        return "user:%s" % user_id


class HardeningMiddleware:
    """Rate limit + headers + request id + JSON access log, ASGI level."""

    def __init__(self, app) -> None:
        self.app = app
        self.limiter = RateLimiter()
        self._tenants = _TenantCache()

    def _buckets(self, scope):
        """(token_key, tenant_key, tenant_label) for this request."""
        client = scope.get("client") or ("unknown", 0)
        ip_key = "ip:%s" % client[0]
        authorization = _header(scope, b"authorization")
        if not authorization.startswith("Bearer "):
            return ip_key, ip_key, None
        token = authorization.split(" ", 1)[1].strip()
        token_key = "tok:%s" % hashlib.sha256(token.encode()).hexdigest()[:16]
        try:
            from .security import decode_token

            payload = decode_token(token)
        except Exception:  # noqa: BLE001 - invalid token: token-hash bucket
            return token_key, ip_key, None
        tenant_key = self._tenants.tenant_key(
            payload.get("sub"), _header(scope, b"x-tenant-id"))
        label = tenant_key.split(":", 1)[1] if tenant_key.startswith("tenant:") else None
        return token_key, tenant_key, label

    def _rate_limited(self, scope):
        """Retry-After seconds if this request is over a limit, else None."""
        path = scope.get("path", "")
        if path in EXEMPT_PATHS or not path.startswith("/api/"):
            return None, None
        if os.getenv("RATE_LIMIT_ENABLED", "1").strip().lower() in ("0", "false", "off"):
            return None, None
        window = _env_int("RATE_LIMIT_WINDOW_SECONDS", 60)
        token_key, tenant_key, label = self._buckets(scope)
        token_limit = _env_int("RATE_LIMIT_TOKEN_PER_WINDOW", 3000)
        tenant_limit = _env_int("RATE_LIMIT_TENANT_PER_WINDOW", 10000)
        if scope.get("method") == "POST" and _is_expensive_path(path):
            expensive_limit = _env_int(
                "RATE_LIMIT_EXPENSIVE_PER_WINDOW", 60)
            allowed, retry = self.limiter.check(
                tenant_key + ":expensive", expensive_limit, window)
            if not allowed:
                return retry, label
        if token_key == tenant_key:
            # Unauthenticated: both buckets are the client IP. Count the
            # request once, against the tighter of the two limits.
            allowed, retry = self.limiter.check(
                token_key, min(token_limit, tenant_limit), window)
            return (retry, label) if not allowed else (None, label)
        allowed, retry = self.limiter.check(token_key, token_limit, window)
        if not allowed:
            return retry, label
        allowed, retry = self.limiter.check(tenant_key, tenant_limit, window)
        if not allowed:
            return retry, label
        return None, label

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        incoming = _header(scope, b"x-request-id").strip()
        request_id = incoming if _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
        scope["request_id"] = request_id
        from .ops.logging_ext import bind_context, clear_context
        _ctx_tokens = bind_context(request_id=request_id)
        retry_after, tenant_label = self._rate_limited(scope)
        if tenant_label is not None:
            _ctx_tokens += bind_context(tenant_id=tenant_label)
        status = {"code": 0}

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                present = {key.lower() for key, _ in message.get("headers") or []}
                extra = [(k, v) for k, v in security_headers(scope)
                         if k not in present]
                if b"x-request-id" not in present:
                    extra.append((b"x-request-id", request_id.encode()))
                message = {**message,
                           "headers": list(message.get("headers") or []) + extra}
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                try:  # M5: app-level metrics + 5xx alert rule (never break traffic)
                    from .ops.alerts import record_http_error
                    from .ops.metrics import record_http
                    record_http(scope.get("method", ""), status["code"],
                                time.perf_counter() - started)
                    record_http_error(status["code"], scope.get("path", ""))
                except Exception:  # noqa: BLE001
                    pass
                log_request({
                    "event": "http_request",
                    "request_id": request_id,
                    "method": scope.get("method", ""),
                    "path": scope.get("path", ""),
                    "status": status["code"],
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                    "tenant_id": tenant_label,
                })

        if retry_after is not None:
            body = json.dumps({"detail": "rate limit exceeded"}).encode()
            await send_with_headers({
                "type": "http.response.start", "status": 429,
                "headers": [(b"content-type", b"application/json"),
                            (b"retry-after", str(retry_after).encode()),
                            (b"content-length", str(len(body)).encode())]})
            await send_with_headers(
                {"type": "http.response.body", "body": body})
            clear_context(_ctx_tokens)
            return
        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            clear_context(_ctx_tokens)
