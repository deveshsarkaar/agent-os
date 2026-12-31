"""Shared, credential-late HTTP contract for standalone integration tools."""
from __future__ import annotations

import os
import sys
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

import httpx

from . import _quota
from ._resilience import (
    RETRYABLE_METHODS,
    RETRYABLE_STATUSES,
    attempt_budget,
    backoff_delay,
    policy_from_env,
    record_attempts,
    retry_after_seconds,
    sleep,
)
from ._observability import (
    is_secret_name,
    record_call,
    redact_text,
    register_env_secrets,
    register_secret,
)


class IntegrationError(Exception):
    """The adapter could not complete an operation."""


class NotConfigured(IntegrationError):
    """One or more of the adapter's required environment variables are absent."""


class RateLimited(IntegrationError):
    """This tenant has used up the provider quota for this adapter.

    The request was never sent. ``retry_after`` is how long the sliding window
    needs before it admits another call.
    """

    def __init__(self, message: str, retry_after: float = 0.0) -> None:
        super().__init__(message)
        self.retry_after = retry_after


# An idempotency key declared by a tool's input schema reaches ``call`` through
# this context, so every adapter gets the same deduplication without repeating
# the wiring in each one.
_DECLARED_IDEMPOTENCY: ContextVar[str | None] = ContextVar(
    "adapter_declared_idempotency", default=None
)


@dataclass(frozen=True)
class AdapterResult:
    ok: bool
    provider: str
    action: str
    reference: str
    raw: dict = field(repr=False)


def _redact_transport_trace(event: str, info: dict) -> None:
    # HTTPX's trace extension is called before httpcore formats its DEBUG
    # record. Completed/failed events use temporary trace-only dictionaries;
    # drop response values (which can include private Location headers) and
    # exceptions without changing the actual result or process logging config.
    if event.endswith(".complete"):
        info.pop("return_value", None)
    elif event.endswith(".failed"):
        info.pop("exception", None)


class Adapter:
    key: str
    department: str
    auth: tuple[str, ...] = ()
    base_url: str

    #: Header a provider reads to deduplicate a repeated request. A caller that
    #: sets it makes its own POST safe to retry; adapters whose provider uses a
    #: different header name override it.
    IDEMPOTENCY_HEADER = "Idempotency-Key"
    DEFAULT_TIMEOUT_SECONDS = 15.0

    def configured(self) -> bool:
        """Check presence, not validity or live connectivity."""
        return all(os.getenv(name, "").strip() for name in self.auth)

    def _check_configured(self) -> None:
        if not self.configured():
            raise NotConfigured(f"{self.key}: not configured")

    def secret(self, env_name: str) -> str:
        value = os.getenv(env_name, "")
        if not value.strip():
            raise NotConfigured(f"{self.key}: not configured")
        # Every credential an adapter actually reads becomes a redaction target,
        # so it cannot surface through a log record or an error message later.
        # A setting read through this accessor (a region, an account id) is not.
        if is_secret_name(env_name):
            register_secret(value)
        return value

    def tools(self) -> list[dict]:
        raise NotImplementedError

    def execute(self, action: str, params: dict) -> AdapterResult:
        """Run one tool, timing it and recording a structured, secret-free event."""
        register_env_secrets(self.auth)
        started = time.perf_counter()
        try:
            result = self._validated_execute(action, params)
        except IntegrationError as error:
            self._record_event(action, started, "error", error)
            message = redact_text(str(error))
            if message != str(error):
                raise type(error)(message) from None
            raise
        self._record_event(action, started, "ok", None)
        return result

    def _validated_execute(self, action: str, params: dict) -> AdapterResult:
        self._check_configured()
        tool = next((tool for tool in self.tools() if tool["name"] == action), None)
        if tool is None:
            raise IntegrationError(f"{self.key}: unknown action")
        if not isinstance(params, dict):
            raise IntegrationError(f"{self.key}: params must be an object")
        if any(name not in params for name in tool["input_schema"].get("required", ())):
            raise IntegrationError(f"{self.key}: missing required input")
        declared = (
            params.get("idempotency_key")
            if "idempotency_key" in tool["input_schema"].get("properties", {})
            else None
        )
        token = _DECLARED_IDEMPOTENCY.set(declared if isinstance(declared, str) else None)
        try:
            return self._execute(action, params)
        finally:
            _DECLARED_IDEMPOTENCY.reset(token)

    def _record_event(self, action: str, started: float, status: str,
                      error: BaseException | None) -> None:
        record_call(
            adapter=self.key,
            action=action,
            status=status,
            latency_ms=(time.perf_counter() - started) * 1000.0,
            attempts=self._attempts_used(),
            error=error,
        )

    @staticmethod
    def _attempts_used() -> int:
        """Attempts the transport needed, when the retry module is present."""
        resilience = sys.modules.get("app.integrations.adapters._resilience")
        return resilience.attempts_used() if resilience is not None else 1

    def _record_event(self, action: str, started: float, status: str,
                      error: BaseException | None) -> None:
        record_call(
            adapter=self.key,
            action=action,
            status=status,
            latency_ms=(time.perf_counter() - started) * 1000.0,
            attempts=self._attempts_used(),
            error=error,
        )

    @staticmethod
    def _attempts_used() -> int:
        """Attempts the transport needed, when the retry module is present."""
        resilience = sys.modules.get("app.integrations.adapters._resilience")
        return resilience.attempts_used() if resilience is not None else 1

    def _execute(self, action: str, params: dict) -> AdapterResult:
        raise NotImplementedError

    def call(
        self, method: str, path: str, *, base_url: str | None = None,
        auth: tuple[str, str] | httpx.BasicAuth | None = None,
        idempotency_key: str | None = None, **kwargs,
    ) -> httpx.Response:
        """Send one request, with no redirects, proxies, or URL logging.

        Paths are relative to the configured HTTPS provider base. A regional
        base override must come from trusted, provider-specific configuration.
        Mock ``httpx.HTTPTransport.handle_request`` to inspect prepared requests.

        A provider that is busy (429, 5xx) or unreachable is retried with
        exponential backoff, honouring ``Retry-After``, but only when repeating
        the call is safe: reads, or a call carrying an idempotency key. Anything
        else is attempted exactly once, so a message, call or payment is never
        sent twice by this layer.

        Every attempt passes the shared per-tenant quota first. When the tenant
        has used its allowance the call fails with ``RateLimited`` and no
        request leaves the process.
        """
        self._check_configured()
        headers = dict(kwargs.pop("headers", None) or {})
        if idempotency_key is None:
            idempotency_key = _DECLARED_IDEMPOTENCY.get()
        if idempotency_key is not None:
            headers[self.IDEMPOTENCY_HEADER] = self._idempotency_value(idempotency_key)
        retryable = method.upper() in RETRYABLE_METHODS or any(
            name.lower() == self.IDEMPOTENCY_HEADER.lower() for name in headers
        )
        policy = policy_from_env()
        attempts = attempt_budget(retryable, policy)
        build = self._request_factory(method, path, base_url, auth, headers, kwargs)
        attempt = 0
        while True:
            attempt += 1
            record_attempts(attempt)
            admission = _quota.check(self.key)
            if not admission.allowed:
                raise RateLimited(
                    f"{self.key}: rate limit exceeded", admission.retry_after
                )
            try:
                response = self._round_trip(build())
            except httpx.TransportError:
                if attempt < attempts:
                    sleep(backoff_delay(attempt, policy))
                    continue
                raise IntegrationError(f"{self.key}: request failed") from None
            if 200 <= response.status_code < 300:
                return response
            if response.status_code in RETRYABLE_STATUSES and attempt < attempts:
                wait = retry_after_seconds(response, policy)
                sleep(backoff_delay(attempt, policy) if wait is None else wait)
                continue
            raise IntegrationError(f"{self.key}: HTTP {response.status_code}")

    def _request_factory(self, method, path, base_url, auth, headers, kwargs):
        """Validate the URL once and build a fresh request for every attempt."""
        try:
            root = (base_url or self.base_url).rstrip("/")
            parsed = urlsplit(root)
            path_parts = urlsplit(path)
            decoded_path = unquote(path)
            if (
                parsed.scheme != "https" or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or "\\" in root
                or decoded_path.startswith("//") or "\\" in decoded_path
                or path_parts.netloc or path_parts.fragment
                or any(part in {".", ".."} for part in decoded_path.split("/"))
            ):
                raise ValueError
            url = f"{root}/{path.lstrip('/')}" if path else root
            timeout = httpx.Timeout(self._timeout_seconds()).as_dict()
        except (httpx.InvalidURL, OSError, ValueError, TypeError):
            raise IntegrationError(f"{self.key}: request failed") from None

        def build() -> httpx.Request:
            try:
                request = httpx.Request(method, url, headers=headers or None, **kwargs)
                request.extensions["timeout"] = dict(timeout)
                request.extensions["trace"] = _redact_transport_trace
                if auth is not None:
                    basic = httpx.BasicAuth(*auth) if isinstance(auth, tuple) else auth
                    request = next(basic.auth_flow(request))
                return request
            except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError, TypeError):
                raise IntegrationError(f"{self.key}: request failed") from None

        return build

    def _round_trip(self, request: httpx.Request) -> httpx.Response:
        """One transport round trip; the response is read and closed either way."""
        # Client.request logs the complete URL at INFO, including any key
        # required by a provider in its path or query. Use the HTTPX
        # transport directly instead; it does not emit that request log.
        with httpx.HTTPTransport() as transport:
            response = transport.handle_request(request)
            try:
                response.read()
            finally:
                response.close()
        return response

    def _timeout_seconds(self) -> float:
        raw = os.getenv("ADAPTER_HTTP_TIMEOUT_SECONDS", "").strip()
        try:
            value = float(raw) if raw else self.DEFAULT_TIMEOUT_SECONDS
        except ValueError:
            return self.DEFAULT_TIMEOUT_SECONDS
        if value != value or not 1.0 <= value <= 60.0:
            return self.DEFAULT_TIMEOUT_SECONDS
        return value

    def _idempotency_value(self, value: object) -> str:
        """A key the provider can deduplicate on: printable, bounded, non-empty."""
        if (
            not isinstance(value, str) or not 1 <= len(value) <= 255
            or any(not 32 <= ord(char) <= 126 for char in value)
        ):
            raise IntegrationError(f"{self.key}: invalid idempotency key")
        return value

    def json(self, response: httpx.Response) -> dict:
        """Read a provider JSON object without exposing parse input on error."""
        try:
            data = response.json()
        except (ValueError, UnicodeError):
            raise IntegrationError(f"{self.key}: invalid JSON response") from None
        if not isinstance(data, dict):
            raise IntegrationError(f"{self.key}: expected a JSON object")
        return data

    def result(self, action: str, reference: str | int | None, raw: dict) -> AdapterResult:
        """Record success already verified by the provider-specific adapter.

        Use an empty string when a valid response supplies no reference, e.g.
        a successful empty search. Never invent a provider ID.
        """
        return AdapterResult(True, self.key, action, "" if reference is None else str(reference), raw)
