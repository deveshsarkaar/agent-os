"""Approval enforcement for MCP tool calls.

A tool the manifest classes ``read`` runs straight through. A ``write`` or
``paid`` tool needs a grant: a short-lived HMAC token bound to the tool, the
tenant and the exact arguments, so a grant minted for one call cannot be
replayed for another or for a different tenant. Without
``MCP_APPROVAL_SECRET`` nothing can be approved and every write or paid call
is refused - the gate fails closed.

Minting a grant is the approval flow's job, not this module's: whoever owns the
policy decides that a human approved this exact call, then calls
:meth:`ApprovalGate.issue`. This module never decides who may approve, never
reads a credential and never logs one.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from typing import Any, Callable, Mapping

APPROVAL_ENV = "MCP_APPROVAL_SECRET"
DEFAULT_TTL_SECONDS = 600
GATED_CLASSES = frozenset({"write", "paid"})

_TOKEN_VERSION = "v1"


class ApprovalRequired(Exception):
    """A write or paid tool was called without a grant for this exact call."""


class ApprovalUnavailable(ApprovalRequired):
    """No signing secret is configured, so no write or paid call can be granted."""


def arguments_digest(tool: str, tenant_id: int, arguments: Mapping[str, Any]) -> str:
    """Stable fingerprint of one tool call: the tool, the tenant and the arguments."""
    canonical = json.dumps(
        {"tool": tool, "tenant": int(tenant_id), "arguments": dict(arguments)},
        sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ApprovalGate:
    """Issue and check the grant a write or paid MCP tool call needs."""

    def __init__(self, secret: str | None = None,
                 ttl_seconds: int = DEFAULT_TTL_SECONDS,
                 clock: Callable[[], float] = time.time) -> None:
        self._secret = (secret or "").encode("utf-8")
        self._ttl_seconds = int(ttl_seconds)
        self._clock = clock

    @classmethod
    def from_env(cls, **kwargs: Any) -> "ApprovalGate":
        return cls(os.getenv(APPROVAL_ENV, ""), **kwargs)

    @property
    def configured(self) -> bool:
        return bool(self._secret)

    def issue(self, tool: str, tenant_id: int, arguments: Mapping[str, Any],
              ttl_seconds: int | None = None) -> str:
        """Mint a grant for one exact call. Only an approval flow should call this."""
        if not self._secret:
            raise ApprovalUnavailable(
                f"approval unavailable: {APPROVAL_ENV} is not set")
        expires_at = int(self._clock()) + (
            self._ttl_seconds if ttl_seconds is None else int(ttl_seconds))
        digest = arguments_digest(tool, tenant_id, arguments)
        return f"{_TOKEN_VERSION}.{expires_at}.{self._sign(digest, expires_at)}"

    def require(self, tool: str, tenant_id: int, arguments: Mapping[str, Any],
                token: Any) -> None:
        """Refuse the call unless ``token`` is a live grant for it."""
        if not self._secret:
            raise ApprovalUnavailable(
                f"approval unavailable: {APPROVAL_ENV} is not set")
        if not isinstance(token, str) or not token:
            raise ApprovalRequired(
                f"approval required: {tool} is a write or paid tool")
        version, _, rest = token.partition(".")
        expires_raw, _, signature = rest.partition(".")
        try:
            expires_at = int(expires_raw)
        except (TypeError, ValueError):
            raise ApprovalRequired(
                "approval required: malformed approval token") from None
        if version != _TOKEN_VERSION or not signature:
            raise ApprovalRequired(
                "approval required: malformed approval token")
        if expires_at <= int(self._clock()):
            raise ApprovalRequired("approval required: approval token expired")
        expected = self._sign(arguments_digest(tool, tenant_id, arguments), expires_at)
        if not hmac.compare_digest(expected, signature):
            raise ApprovalRequired(
                "approval required: approval token does not match this call")

    def _sign(self, digest: str, expires_at: int) -> str:
        message = f"{digest}.{expires_at}".encode("utf-8")
        return hmac.new(self._secret, message, hashlib.sha256).hexdigest()
