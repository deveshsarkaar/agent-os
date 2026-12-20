"""Shared, credential-late HTTP contract for standalone integration tools."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

import httpx


class IntegrationError(Exception):
    """The adapter could not complete an operation."""


class NotConfigured(IntegrationError):
    """One or more of the adapter's required environment variables are absent."""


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
        return value

    def tools(self) -> list[dict]:
        raise NotImplementedError

    def execute(self, action: str, params: dict) -> AdapterResult:
        self._check_configured()
        tool = next((tool for tool in self.tools() if tool["name"] == action), None)
        if tool is None:
            raise IntegrationError(f"{self.key}: unknown action")
        if not isinstance(params, dict):
            raise IntegrationError(f"{self.key}: params must be an object")
        if any(name not in params for name in tool["input_schema"].get("required", ())):
            raise IntegrationError(f"{self.key}: missing required input")
        return self._execute(action, params)

    def _execute(self, action: str, params: dict) -> AdapterResult:
        raise NotImplementedError

    def call(
        self, method: str, path: str, *, base_url: str | None = None,
        auth: tuple[str, str] | httpx.BasicAuth | None = None, **kwargs,
    ) -> httpx.Response:
        """Send one request, with no redirects, retries, proxies, or URL logging.

        Paths are relative to the configured HTTPS provider base. A regional
        base override must come from trusted, provider-specific configuration.
        Mock ``httpx.HTTPTransport.handle_request`` to inspect prepared requests.
        """
        self._check_configured()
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
            request = httpx.Request(method, url, **kwargs)
            request.extensions["timeout"] = httpx.Timeout(15.0).as_dict()
            request.extensions["trace"] = _redact_transport_trace
            if auth is not None:
                basic = httpx.BasicAuth(*auth) if isinstance(auth, tuple) else auth
                request = next(basic.auth_flow(request))
            # Client.request logs the complete URL at INFO, including any key
            # required by a provider in its path or query. Use the HTTPX
            # transport directly instead; it does not emit that request log.
            with httpx.HTTPTransport() as transport:
                response = transport.handle_request(request)
                try:
                    if not 200 <= response.status_code < 300:
                        raise IntegrationError(f"{self.key}: HTTP {response.status_code}")
                    response.read()
                finally:
                    response.close()
            return response
        except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError, TypeError):
            raise IntegrationError(f"{self.key}: request failed") from None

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
