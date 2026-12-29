"""Google Calendar + Gmail connector (M-PROD-05).

Tenant-wise OAuth2 with credentials resolved only through environment
references, the same pattern the rest of the codebase uses
(``app.connectors.base.missing``, ``app.integrations.adapters.base``,
``app.setup.routes``):

* App credentials: ``GOOGLE_OAUTH_CLIENT_ID`` / ``GOOGLE_OAUTH_CLIENT_SECRET``
  (the ``GMAIL_CLIENT_ID`` / ``GMAIL_CLIENT_SECRET`` names already listed in
  ``app.integrations.catalog`` are accepted as fallbacks) plus
  ``GOOGLE_OAUTH_REDIRECT_URI``.
* One refresh token per tenant, referenced by name only:
  ``GOOGLE_REFRESH_TOKEN_TENANT_<tenant_id>``. There is deliberately no
  shared/global token fallback, so tenant A's token can never be used for
  tenant B. The OAuth callback writes the token it receives into the server
  ``.env`` file (0600, like ``app.setup.routes.write_env_key``) and into this
  process's environment; the token value is never stored in the database,
  never logged and never returned in a response.
* No credential table is added: a new tenant table would have to join
  ``app.db.RLS_TENANT_TABLES`` (outside this ticket's file fence) or the RLS
  coverage test fails, so token state lives in the env reference and meeting
  confirmation state lives in the existing ``event_outbox`` payload.

Missing credentials are honest: status is ``not_connected`` with the missing
env-var *names* (never values), and meeting confirmation runs as ``dry_run``
without touching Google. Nothing here fakes success.

Minimal scopes only: ``calendar.events`` + ``gmail.send``.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlencode

import httpx

from ..config import settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
CALENDAR_API = "https://www.googleapis.com/calendar/v3"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1"
SCOPES = (
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/gmail.send",
)
STATE_TTL_SECONDS = 600
MAX_ATTEMPTS = 3
_BACKOFF_SECONDS = (0.5, 1.0, 2.0)
_MAX_RETRY_AFTER_SECONDS = 5.0
_TOKEN_VALUE_RE = re.compile(r"^[A-Za-z0-9._\-/]{10,512}$")
_ROOT = Path(__file__).resolve().parents[2]

# Nonces of states already redeemed by the callback (single-use CSRF guard).
# Process-local by design; a state also expires after STATE_TTL_SECONDS.
_used_state_nonces: Dict[str, int] = {}


class GoogleError(RuntimeError):
    """A Google call failed. ``code`` is machine-readable, never secret-bearing.

    Codes: ``not_connected``, ``auth_expired``, ``quota_exceeded``,
    ``invalid_request``, ``google_unavailable``, ``invalid_state``.
    """

    def __init__(self, code: str, message: str, status: Optional[int] = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _env(*names: str) -> str:
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def client_id() -> str:
    return _env("GOOGLE_OAUTH_CLIENT_ID", "GMAIL_CLIENT_ID")


def client_secret() -> str:
    return _env("GOOGLE_OAUTH_CLIENT_SECRET", "GMAIL_CLIENT_SECRET")


def redirect_uri() -> str:
    return _env("GOOGLE_OAUTH_REDIRECT_URI")


def token_ref(tenant_id: int) -> str:
    """Env-var name holding this tenant's refresh token (a ref, not a value)."""
    return "GOOGLE_REFRESH_TOKEN_TENANT_%d" % int(tenant_id)


def refresh_token(tenant_id: int) -> str:
    return os.environ.get(token_ref(tenant_id), "").strip()


def missing_app_env() -> List[str]:
    missing = []
    if not client_id():
        missing.append("GOOGLE_OAUTH_CLIENT_ID")
    if not client_secret():
        missing.append("GOOGLE_OAUTH_CLIENT_SECRET")
    if not redirect_uri():
        missing.append("GOOGLE_OAUTH_REDIRECT_URI")
    return missing


def connection_status(tenant_id: int) -> Dict[str, Any]:
    """Honest presence check: names of missing refs, never values, no live call."""
    missing = missing_app_env()
    if missing:
        return {"status": "not_connected", "provider": "google",
                "reason": "google app credentials are not configured",
                "missing_env": missing, "token_ref": token_ref(tenant_id)}
    if not refresh_token(tenant_id):
        return {"status": "not_connected", "provider": "google",
                "reason": "tenant has not connected a Google account",
                "missing_env": [token_ref(tenant_id)],
                "token_ref": token_ref(tenant_id)}
    return {"status": "connected", "provider": "google",
            "reason": "app credentials and tenant refresh token are configured",
            "missing_env": [], "token_ref": token_ref(tenant_id),
            "scopes": list(SCOPES)}


def is_connected(tenant_id: int) -> bool:
    return connection_status(tenant_id)["status"] == "connected"


# ---------------------------------------------------------------- OAuth state

def _state_secret() -> bytes:
    return _env("GOOGLE_OAUTH_STATE_SECRET").encode() or settings.jwt_secret.encode()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def make_state(tenant_id: int, now: Optional[int] = None) -> str:
    payload = {"tenant_id": int(tenant_id), "nonce": secrets.token_hex(16),
               "exp": int(now if now is not None else time.time()) + STATE_TTL_SECONDS}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    sig = _b64(hmac.new(_state_secret(), body.encode(), hashlib.sha256).digest())
    return body + "." + sig


def verify_state(state: str, now: Optional[int] = None) -> int:
    """Validate the callback ``state`` (CSRF) and return its tenant_id.

    Raises GoogleError(invalid_state) on a bad signature, an expired state,
    or a state that was already redeemed once.
    """
    current = int(now if now is not None else time.time())
    try:
        body, _, sig = (state or "").partition(".")
        expected = _b64(hmac.new(_state_secret(), body.encode(),
                                 hashlib.sha256).digest())
        if not body or not hmac.compare_digest(sig, expected):
            raise ValueError("signature")
        payload = json.loads(_unb64(body))
        tenant_id = int(payload["tenant_id"])
        nonce = str(payload["nonce"])
        exp = int(payload["exp"])
    except (ValueError, KeyError, TypeError) as exc:
        raise GoogleError("invalid_state", "oauth state is invalid") from exc
    if exp < current:
        raise GoogleError("invalid_state", "oauth state has expired")
    for used, used_exp in list(_used_state_nonces.items()):
        if used_exp < current:
            del _used_state_nonces[used]
    if nonce in _used_state_nonces:
        raise GoogleError("invalid_state", "oauth state was already used")
    _used_state_nonces[nonce] = exp
    return tenant_id


def authorization_url(tenant_id: int) -> str:
    missing = missing_app_env()
    if missing:
        raise GoogleError(
            "not_connected",
            "google app credentials are not configured: %s" % ", ".join(missing))
    params = {
        "client_id": client_id(),
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "false",
        "state": make_state(tenant_id),
    }
    return AUTH_URL + "?" + urlencode(params)


def store_refresh_token(tenant_id: int, value: str) -> str:
    """Persist a tenant refresh token via its env ref; returns the ref name.

    Writes the server ``.env`` (0600) exactly like the setup key writer and
    exports it into this process. The value is validated against a strict
    charset first so it can never inject extra env lines.
    """
    value = (value or "").strip()
    if not _TOKEN_VALUE_RE.match(value):
        raise GoogleError("invalid_request",
                          "google returned a malformed refresh token")
    ref = token_ref(tenant_id)
    env_file = Path(os.getenv("AGENT_OS_ENV_FILE", str(_ROOT / ".env")))
    env_file.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.split("=", 1)[0].strip() == ref:
                continue
            lines.append(line)
    lines.append("%s=%s" % (ref, value))
    env_file.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    try:
        os.chmod(env_file, 0o600)
    except OSError:
        pass
    os.environ[ref] = value
    return ref


# ---------------------------------------------------------------- HTTP client

def _error_code(status: int, body: Dict[str, Any]) -> str:
    error = body.get("error") if isinstance(body, dict) else None
    reason = ""
    if isinstance(error, dict):
        details = error.get("errors") or []
        if details and isinstance(details[0], dict):
            reason = str(details[0].get("reason") or "")
        reason = reason or str(error.get("status") or "")
    elif isinstance(error, str):
        reason = error
    if status == 401 or reason in ("invalid_grant", "invalid_client",
                                   "unauthorized_client"):
        return "auth_expired"
    if status == 429 or reason in ("rateLimitExceeded", "userRateLimitExceeded",
                                   "quotaExceeded", "RESOURCE_EXHAUSTED"):
        return "quota_exceeded"
    if status in (400, 403, 404, 409, 422):
        return "invalid_request"
    return "google_unavailable"


class GoogleClient:
    """Thin Calendar/Gmail/OAuth client with bounded retry on 429/5xx.

    ``transport`` is injectable so tests mock HTTP with no live network.
    Requests go through the transport directly (like
    ``app.integrations.adapters.base``) so no URL or header is ever logged.
    """

    def __init__(self, transport: Optional[httpx.BaseTransport] = None,
                 sleep: Callable[[float], None] = time.sleep,
                 timeout: float = 15.0) -> None:
        self._transport = transport
        self._sleep = sleep
        self._timeout = timeout

    def _send_once(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        request = httpx.Request(method, url, **kwargs)
        request.extensions["timeout"] = httpx.Timeout(self._timeout).as_dict()
        transport = self._transport or httpx.HTTPTransport()
        close = self._transport is None
        try:
            response = transport.handle_request(request)
            response.read()
            return response
        finally:
            if close:
                transport.close()

    def _request(self, method: str, url: str, **kwargs: Any) -> Dict[str, Any]:
        last_error: Optional[GoogleError] = None
        for attempt in range(MAX_ATTEMPTS):
            try:
                response = self._send_once(method, url, **kwargs)
            except (httpx.HTTPError, OSError) as exc:
                last_error = GoogleError(
                    "google_unavailable", "google request failed (network)")
                last_error.__cause__ = exc
                if attempt + 1 < MAX_ATTEMPTS:
                    self._sleep(_BACKOFF_SECONDS[attempt])
                    continue
                raise last_error from None
            if 200 <= response.status_code < 300:
                if not response.content:
                    return {}
                try:
                    data = response.json()
                except ValueError as exc:
                    raise GoogleError("google_unavailable",
                                      "google returned a non-JSON response",
                                      status=response.status_code) from exc
                return data if isinstance(data, dict) else {"value": data}
            try:
                body = response.json()
            except ValueError:
                body = {}
            if not isinstance(body, dict):
                body = {}
            code = _error_code(response.status_code, body)
            last_error = GoogleError(
                code, "google request failed: %s (HTTP %d)"
                % (code, response.status_code), status=response.status_code)
            transient = response.status_code == 429 or response.status_code >= 500
            if transient and attempt + 1 < MAX_ATTEMPTS:
                delay = _BACKOFF_SECONDS[attempt]
                retry_after = response.headers.get("Retry-After", "")
                if retry_after.isdigit():
                    delay = min(float(retry_after), _MAX_RETRY_AFTER_SECONDS)
                self._sleep(delay)
                continue
            raise last_error
        raise last_error or GoogleError("google_unavailable",
                                        "google request failed")

    def _token_request(self, form: Dict[str, str]) -> Dict[str, Any]:
        return self._request("POST", TOKEN_URL, data=form)

    def exchange_code(self, code: str) -> Dict[str, Any]:
        missing = missing_app_env()
        if missing:
            raise GoogleError(
                "not_connected",
                "google app credentials are not configured: %s"
                % ", ".join(missing))
        return self._token_request({
            "code": code,
            "client_id": client_id(),
            "client_secret": client_secret(),
            "redirect_uri": redirect_uri(),
            "grant_type": "authorization_code",
        })

    def access_token(self, tenant_id: int) -> str:
        """Refresh this tenant's access token from its own env ref only."""
        status = connection_status(tenant_id)
        if status["status"] != "connected":
            raise GoogleError("not_connected", status["reason"])
        data = self._token_request({
            "client_id": client_id(),
            "client_secret": client_secret(),
            "refresh_token": refresh_token(tenant_id),
            "grant_type": "refresh_token",
        })
        token = str(data.get("access_token") or "")
        if not token:
            raise GoogleError("auth_expired",
                              "google did not return an access token")
        return token

    def create_calendar_event(self, access_token: str,
                              event: Dict[str, Any]) -> Dict[str, Any]:
        calendar_id = _env("GOOGLE_CALENDAR_ID") or "primary"
        return self._request(
            "POST", "%s/calendars/%s/events" % (CALENDAR_API, calendar_id),
            headers={"Authorization": "Bearer %s" % access_token},
            json=event)

    def send_gmail(self, access_token: str, raw_message: str) -> Dict[str, Any]:
        return self._request(
            "POST", "%s/users/me/messages/send" % GMAIL_API,
            headers={"Authorization": "Bearer %s" % access_token},
            json={"raw": raw_message})
