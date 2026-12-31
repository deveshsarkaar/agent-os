"""Secrets vault integration interface (M7).

One resolver, three backends, no new dependency (httpx is already in
requirements.txt):

* ``EnvBackend``   — process environment (today's behaviour).
* ``FileBackend``  — a directory of one-file-per-secret (Docker/K8s
  secret mounts) or a single JSON file. Values are re-read on cache
  expiry, so a rotated mount is picked up without a restart.
* ``VaultBackend`` — HashiCorp Vault KV-v2 over HTTP. The Vault token
  itself is read from an environment variable *by name* at call time;
  it is never stored on the object, logged, or put in a URL.

Rotation-friendliness: ``SecretResolver`` caches each value for a short
TTL (default 60s) and exposes ``invalidate()`` / ``rotate()`` so callers
can force a re-read after a known rotation. A backend that starts
failing after a value was cached keeps serving the cached value until
its TTL expires, then fails loudly — it never silently serves stale
secrets forever, and never falls back to a hard-coded default.

Values are returned as :class:`SecretValue`, whose ``repr``/``str`` are
redacted; call ``.reveal()`` at the exact point of use. Nothing in this
module logs a value — log lines carry the secret *name* and backend
only. There is no real vault connection in tests: ``VaultBackend``
takes an injectable httpx transport.
"""
import json
import logging
import os
import threading
import time
from pathlib import Path

logger = logging.getLogger("agentos.dataprotection.secrets")


class SecretNotFound(LookupError):
    """Raised when no backend has the requested secret. Name only."""


class SecretBackendError(RuntimeError):
    """A backend failed (network, auth, malformed payload). No values."""


class SecretValue:
    """A secret that cannot leak through repr/str/format/logging."""

    __slots__ = ("_value", "name", "source")

    def __init__(self, name: str, value: str, source: str = "") -> None:
        self.name = name
        self.source = source
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "SecretValue(name=%r, source=%r, value=[redacted])" % (
            self.name, self.source)

    __str__ = __repr__

    def __format__(self, spec: str) -> str:
        return format(repr(self), spec)

    def __bool__(self) -> bool:
        return bool(self._value)


# ---------------------------------------------------------------- backends
class EnvBackend:
    """Reads ``<PREFIX><NAME>`` from the process environment."""

    name = "env"

    def __init__(self, prefix: str = "", environ=None) -> None:
        self._prefix = prefix
        self._environ = os.environ if environ is None else environ

    def get(self, secret_name: str):
        value = self._environ.get(self._prefix + secret_name)
        return value if value else None


class FileBackend:
    """Directory of one file per secret, or one JSON object file.

    Directory mode: file name is the secret name (exact, then
    lower-case), content is the value (trailing newline stripped).
    JSON mode: ``{"NAME": "value", ...}``. Path traversal in a secret
    name is refused outright.
    """

    name = "file"

    def __init__(self, path) -> None:
        self._path = Path(path)

    def get(self, secret_name: str):
        if "/" in secret_name or "\\" in secret_name or secret_name in ("", ".", ".."):
            raise SecretBackendError("invalid secret name for file backend")
        if self._path.is_dir():
            for candidate in (self._path / secret_name,
                              self._path / secret_name.lower()):
                if candidate.is_file():
                    return candidate.read_text(encoding="utf-8").rstrip("\n") or None
            return None
        if self._path.is_file():
            try:
                data = json.loads(self._path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise SecretBackendError("secrets file unreadable") from exc
            if not isinstance(data, dict):
                raise SecretBackendError("secrets file is not a JSON object")
            value = data.get(secret_name)
            return str(value) if value else None
        return None


class VaultBackend:
    """HashiCorp Vault KV-v2 read over HTTP (httpx, injectable transport).

    ``GET {addr}/v1/{mount}/data/{path_prefix}{name}`` with the
    ``X-Vault-Token`` header. The token is fetched from the environment
    variable named by ``token_env`` on every call, so rotating the
    token itself needs no code change. ``field`` selects which key of
    the KV entry holds the value (default ``"value"``); a KV entry
    whose data has a key equal to the secret name wins over ``field``.
    """

    name = "vault"

    def __init__(self, addr: str, mount: str = "secret",
                 path_prefix: str = "agentos/",
                 token_env: str = "VAULT_TOKEN", field: str = "value",
                 timeout: float = 5.0, transport=None) -> None:
        if not addr or not addr.startswith(("http://", "https://")):
            raise SecretBackendError("vault addr must be an http(s) URL")
        self._addr = addr.rstrip("/")
        self._mount = mount.strip("/")
        self._prefix = path_prefix.strip("/") + ("/" if path_prefix.strip("/") else "")
        self._token_env = token_env
        self._field = field
        self._timeout = timeout
        self._transport = transport

    def get(self, secret_name: str):
        token = os.getenv(self._token_env, "")
        if not token:
            raise SecretBackendError(
                "vault token env %s is not set" % self._token_env)
        import httpx

        url = "%s/v1/%s/data/%s%s" % (
            self._addr, self._mount, self._prefix, secret_name.lower())
        try:
            with httpx.Client(timeout=self._timeout,
                              transport=self._transport) as client:
                response = client.get(url, headers={"X-Vault-Token": token})
        except Exception as exc:  # noqa: BLE001 - normalised, value-free
            raise SecretBackendError("vault request failed: %s"
                                     % type(exc).__name__) from exc
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise SecretBackendError(
                "vault returned HTTP %d" % response.status_code)
        try:
            data = response.json()["data"]["data"]
        except (ValueError, KeyError, TypeError) as exc:
            raise SecretBackendError("vault response malformed") from exc
        if not isinstance(data, dict):
            raise SecretBackendError("vault response malformed")
        value = data.get(secret_name, data.get(self._field))
        return str(value) if value else None


# ---------------------------------------------------------------- resolver
class SecretResolver:
    """Ordered backend chain + short-TTL cache (rotation-friendly).

    Backends are tried in order; the first hit wins. A backend raising
    :class:`SecretBackendError` is logged (name only) and the chain
    continues — one broken backend must not hide a secret another
    backend has — but if *every* backend errors or misses, the lookup
    fails with :class:`SecretNotFound` instead of inventing a default.
    """

    def __init__(self, backends, cache_ttl_seconds: float = 60.0,
                 clock=time.monotonic) -> None:
        if not backends:
            raise ValueError("at least one secrets backend is required")
        self._backends = list(backends)
        self._ttl = max(0.0, float(cache_ttl_seconds))
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: dict = {}  # name -> (SecretValue, expires_at)

    def get(self, secret_name: str, required: bool = True):
        now = self._clock()
        with self._lock:
            hit = self._cache.get(secret_name)
            if hit and hit[1] > now:
                return hit[0]
        errors = 0
        for backend in self._backends:
            try:
                raw = backend.get(secret_name)
            except SecretBackendError:
                errors += 1
                logger.warning("secrets backend %s failed for %s",
                               getattr(backend, "name", "?"), secret_name)
                continue
            if raw:
                value = SecretValue(secret_name, raw,
                                    getattr(backend, "name", "?"))
                with self._lock:
                    self._cache[secret_name] = (value, now + self._ttl)
                logger.debug("secret %s resolved via %s",
                             secret_name, value.source)
                return value
        if required:
            raise SecretNotFound(
                "secret %s not found (%d backend error(s))"
                % (secret_name, errors))
        return None

    def invalidate(self, secret_name: str = None) -> None:
        """Drop one cached value (or all) so the next get re-reads."""
        with self._lock:
            if secret_name is None:
                self._cache.clear()
            else:
                self._cache.pop(secret_name, None)

    def rotate(self, secret_name: str):
        """Force a fresh read after a known rotation; returns new value."""
        self.invalidate(secret_name)
        return self.get(secret_name)


def resolver_from_env(environ=None) -> SecretResolver:
    """Build the resolver from ``SECRETS_*`` env vars.

    ``SECRETS_BACKENDS`` is a comma list, default ``env``. Recognised:
    ``env`` (``SECRETS_ENV_PREFIX``), ``file`` (``SECRETS_FILE`` path),
    ``vault`` (``VAULT_ADDR``, ``VAULT_MOUNT``, ``VAULT_PATH_PREFIX``,
    ``VAULT_TOKEN``). ``SECRETS_CACHE_TTL_SECONDS`` default 60.
    Unknown backend names fail loudly at startup, not at first use.
    """
    env = os.environ if environ is None else environ
    names = [part.strip().lower() for part in
             env.get("SECRETS_BACKENDS", "env").split(",") if part.strip()]
    backends = []
    for name in names:
        if name == "env":
            backends.append(EnvBackend(env.get("SECRETS_ENV_PREFIX", ""), env))
        elif name == "file":
            path = env.get("SECRETS_FILE", "")
            if not path:
                raise SecretBackendError("SECRETS_FILE is not set")
            backends.append(FileBackend(path))
        elif name == "vault":
            backends.append(VaultBackend(
                addr=env.get("VAULT_ADDR", ""),
                mount=env.get("VAULT_MOUNT", "secret"),
                path_prefix=env.get("VAULT_PATH_PREFIX", "agentos/")))
        else:
            raise SecretBackendError("unknown secrets backend %r" % name)
    try:
        ttl = float(env.get("SECRETS_CACHE_TTL_SECONDS", "60"))
    except ValueError:
        ttl = 60.0
    return SecretResolver(backends, cache_ttl_seconds=ttl)
