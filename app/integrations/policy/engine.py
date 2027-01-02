"""Approval policy for adapter tools: one class per action, enforced and audited.

``app.integrations.adapters.manifest`` declares an approval class for every
tool an adapter publishes. This module turns those declarations into the
decision a tool host makes before it runs an action, and into the grant a
human approval becomes.

Approval classes
    ``read``   runs without approval.
    ``write``  needs an approved request bound to this exact call.
    ``paid``   needs an approved request bound to this exact call, issued as a
               paid approval. A write approval never authorises a paid tool.

A grant is bound to the tenant, the tool and a digest of the arguments, and it
expires. A single-use grant is consumed by the call it authorises, so one
approval cannot send the same message twice.

Nothing here reads the environment or performs a request. Arguments are
reduced to a SHA-256 digest before they reach a grant or an audit row, so a
message body, an address or a phone number never lands in either.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from ..adapters.manifest import APPROVAL_CLASSES, all_manifests
from .audit import AuditRecord, AuditSink, InMemoryAuditLog

READ, WRITE, PAID = APPROVAL_CLASSES

DEFAULT_GRANT_TTL_SECONDS = 900
DEFAULT_MAX_GRANTS = 2048

#: Why a call was refused. Stable codes, safe to log or show to a caller.
REASONS = (
    "read",
    "approved",
    "approval_required",
    "unknown_grant",
    "expired_grant",
    "used_grant",
    "tenant_mismatch",
    "tool_mismatch",
    "digest_mismatch",
    "insufficient_class",
)


class PolicyError(Exception):
    """The policy could not decide, or was asked for something it cannot do."""


class UnknownTool(PolicyError):
    """No adapter publishes this tool, so no approval class is known for it."""


class ApprovalRequired(PolicyError):
    """A write or paid tool was called without a grant that covers this call."""

    def __init__(self, tool: str, approval_class: str, params_digest: str, reason: str) -> None:
        super().__init__(f"{tool}: {reason}")
        self.tool = tool
        self.approval_class = approval_class
        self.params_digest = params_digest
        self.reason = reason

    def as_dict(self) -> dict:
        return {
            "tool": self.tool,
            "approval_class": self.approval_class,
            "params_digest": self.params_digest,
            "reason": self.reason,
        }


def _rank(approval_class: str) -> int:
    try:
        return APPROVAL_CLASSES.index(approval_class)
    except ValueError:
        raise PolicyError(f"unknown approval class: {approval_class}") from None


def approval_covers(issued_class: str, required_class: str) -> bool:
    """Whether an approval issued for one class authorises a call of another.

    A paid approval covers a write call; a write approval never covers a paid
    call, because the paid tool is the one that spends money.
    """
    return _rank(issued_class) >= _rank(required_class)


@dataclass(frozen=True)
class ToolPolicy:
    """One adapter tool and the approval it needs before it may run."""

    adapter: str
    tool: str
    approval_class: str
    description: str
    input_schema: Mapping[str, Any] = field(default_factory=dict)

    @property
    def approval_required(self) -> bool:
        return self.approval_class != READ


@dataclass(frozen=True)
class ApprovalRequest:
    """A pending approval, bound to the exact call it was requested for."""

    id: str
    tenant_id: str
    tool: str
    approval_class: str
    params_digest: str
    requested_by: str
    created_at: float

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "tool": self.tool,
            "approval_class": self.approval_class,
            "params_digest": self.params_digest,
            "requested_by": self.requested_by,
            "created_at": self.created_at,
        }


@dataclass
class ApprovalGrant:
    """A decision to allow one exact call, until it expires or is consumed."""

    id: str
    request_id: str
    tenant_id: str
    tool: str
    approval_class: str
    params_digest: str
    issued_by: str
    issued_at: float
    expires_at: float
    single_use: bool = True
    used_at: float | None = None

    @property
    def consumed(self) -> bool:
        return self.used_at is not None

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "request_id": self.request_id,
            "tenant_id": self.tenant_id,
            "tool": self.tool,
            "approval_class": self.approval_class,
            "params_digest": self.params_digest,
            "issued_by": self.issued_by,
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "single_use": self.single_use,
            "used_at": self.used_at,
        }


@dataclass(frozen=True)
class PolicyDecision:
    """The outcome of one authorisation check."""

    allowed: bool
    adapter: str
    tool: str
    approval_class: str
    params_digest: str
    reason: str
    grant_id: str = ""

    def as_dict(self) -> dict:
        return {
            "allowed": self.allowed,
            "adapter": self.adapter,
            "tool": self.tool,
            "approval_class": self.approval_class,
            "params_digest": self.params_digest,
            "reason": self.reason,
            "grant_id": self.grant_id,
        }


def params_digest(params: Mapping[str, Any]) -> str:
    """Return a stable SHA-256 digest of one call's arguments.

    Key order does not change the digest; a changed value does. Arguments that
    are not canonical JSON are refused rather than guessed at, so a grant can
    never be checked against something other than what would run.
    """
    if not isinstance(params, Mapping):
        raise PolicyError("arguments must be an object")
    try:
        canonical = json.dumps(
            dict(params), sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        )
    except (TypeError, ValueError):
        raise PolicyError("arguments are not canonical JSON") from None
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_tool_policies(manifests: list[dict] | None = None) -> dict[str, ToolPolicy]:
    """Build the tool registry from adapter manifests.

    Every published tool must carry a known approval class, and two adapters
    may not publish the same tool name: a duplicate would make the class of a
    call ambiguous, so it is refused instead of resolved.
    """
    source = all_manifests() if manifests is None else manifests
    registry: dict[str, ToolPolicy] = {}
    for manifest in source:
        adapter = manifest["key"]
        for tool in manifest["tools"]:
            approval_class = tool["approval_class"]
            if approval_class not in APPROVAL_CLASSES:
                raise PolicyError(f"{tool['name']}: unknown approval class")
            if tool["name"] in registry:
                raise PolicyError(f"{tool['name']}: published by two adapters")
            registry[tool["name"]] = ToolPolicy(
                adapter=adapter,
                tool=tool["name"],
                approval_class=approval_class,
                description=tool["description"],
                input_schema=dict(tool["input_schema"]),
            )
    return registry


_REGISTRY: dict[str, ToolPolicy] | None = None
_REGISTRY_LOCK = threading.Lock()


def tool_policies() -> dict[str, ToolPolicy]:
    """The cached tool registry for this process."""
    global _REGISTRY
    with _REGISTRY_LOCK:
        if _REGISTRY is None:
            _REGISTRY = load_tool_policies()
        return _REGISTRY


def refresh_tool_policies() -> dict[str, ToolPolicy]:
    """Rebuild the registry; for a host that reloaded its adapters."""
    global _REGISTRY
    with _REGISTRY_LOCK:
        _REGISTRY = load_tool_policies()
        return _REGISTRY


def tool_policy(tool: str) -> ToolPolicy:
    """Return one tool's policy, or raise ``UnknownTool``."""
    policy = tool_policies().get(tool)
    if policy is None:
        raise UnknownTool(f"{tool}: unknown tool")
    return policy


def approval_class_of(tool: str) -> str:
    """Return the approval class of one tool, or raise ``UnknownTool``."""
    return tool_policy(tool).approval_class


class ApprovalPolicy:
    """Requests, grants and enforcement for adapter tools.

    One instance per host process is enough; it keeps grants in memory and
    writes every decision to its audit sink. A host that restarts loses
    pending grants, which fails closed: the call needs a fresh approval.
    """

    def __init__(
        self,
        *,
        audit: AuditSink | None = None,
        grant_ttl_seconds: int = DEFAULT_GRANT_TTL_SECONDS,
        max_grants: int = DEFAULT_MAX_GRANTS,
        clock: Callable[[], float] = time.time,
        policies: Mapping[str, ToolPolicy] | None = None,
    ) -> None:
        if grant_ttl_seconds < 1:
            raise ValueError("grant_ttl_seconds must be positive")
        if max_grants < 1:
            raise ValueError("max_grants must be positive")
        self.audit: AuditSink = audit if audit is not None else InMemoryAuditLog()
        self.grant_ttl_seconds = grant_ttl_seconds
        self.max_grants = max_grants
        self._clock = clock
        self._policies = dict(policies) if policies is not None else None
        self._grants: dict[str, ApprovalGrant] = {}
        self._lock = threading.Lock()

    # -- registry -------------------------------------------------------
    def registry(self) -> dict[str, ToolPolicy]:
        """Every tool this policy knows, keyed by tool name."""
        if self._policies is not None:
            return dict(self._policies)
        return dict(tool_policies())

    def policy_for(self, tool: str) -> ToolPolicy:
        if self._policies is None:
            return tool_policy(tool)
        policy = self._policies.get(tool)
        if policy is None:
            raise UnknownTool(f"{tool}: unknown tool")
        return policy

    # -- requests and decisions ----------------------------------------
    def request(
        self, *, tenant_id: str | int, tool: str, params: Mapping[str, Any],
        requested_by: str = "",
    ) -> ApprovalRequest:
        """Open an approval request for one exact write or paid call."""
        tenant = str(tenant_id)
        try:
            policy = self.policy_for(tool)
        except UnknownTool:
            self._audit("blocked", tool, "", tenant, requested_by, "unknown_tool")
            raise
        if policy.approval_class == READ:
            raise PolicyError(f"{tool}: read tools need no approval")
        digest = params_digest(params)
        request = ApprovalRequest(
            id=_new_id("apr"),
            tenant_id=tenant,
            tool=tool,
            approval_class=policy.approval_class,
            params_digest=digest,
            requested_by=requested_by,
            created_at=self._clock(),
        )
        self._audit("requested", tool, policy.approval_class, tenant, requested_by, "requested", digest)
        return request

    def approve(
        self, request: ApprovalRequest, *, approved_by: str,
        expires_in: int | None = None, single_use: bool = True,
    ) -> ApprovalGrant:
        """Turn a pending request into a grant for exactly the call it names."""
        if not isinstance(request, ApprovalRequest):
            raise PolicyError("request must be an ApprovalRequest")
        ttl = self.grant_ttl_seconds if expires_in is None else int(expires_in)
        if ttl < 1:
            raise ValueError("expires_in must be positive")
        now = self._clock()
        grant = ApprovalGrant(
            id=_new_id("grn"),
            request_id=request.id,
            tenant_id=request.tenant_id,
            tool=request.tool,
            approval_class=request.approval_class,
            params_digest=request.params_digest,
            issued_by=approved_by,
            issued_at=now,
            expires_at=now + ttl,
            single_use=bool(single_use),
        )
        with self._lock:
            self._prune(now)
            self._grants[grant.id] = grant
        self._audit(
            "approved", grant.tool, grant.approval_class, grant.tenant_id,
            approved_by, "approved", grant.params_digest, grant.id,
        )
        return grant

    def reject(self, request: ApprovalRequest, *, rejected_by: str, note: str = "") -> None:
        """Record that a pending request was refused. No grant is created."""
        if not isinstance(request, ApprovalRequest):
            raise PolicyError("request must be an ApprovalRequest")
        self._audit(
            "rejected", request.tool, request.approval_class, request.tenant_id,
            rejected_by, note or "rejected", request.params_digest,
        )

    # -- enforcement ----------------------------------------------------
    def authorize(
        self, *, tenant_id: str | int, tool: str, params: Mapping[str, Any],
        grant_id: str | None = None, actor: str = "",
    ) -> PolicyDecision:
        """Decide whether this exact call may run, and audit the decision.

        A read runs on its own. A write or paid call runs only with a grant
        that matches this tenant, this tool and this argument digest, has not
        expired, has not been used, and was issued for at least this class.
        """
        tenant = str(tenant_id)
        try:
            policy = self.policy_for(tool)
        except UnknownTool:
            self._audit("blocked", tool, "", tenant, actor, "unknown_tool")
            raise
        digest = params_digest(params)
        if policy.approval_class == READ:
            self._audit("allowed", tool, READ, tenant, actor, "read", digest)
            return PolicyDecision(True, policy.adapter, tool, READ, digest, "read")

        now = self._clock()
        grant, reason = self._take_grant(
            grant_id=grant_id or "", tenant=tenant, tool=tool, digest=digest,
            approval_class=policy.approval_class, now=now,
        )
        if reason is not None:
            self._audit(
                "blocked", tool, policy.approval_class, tenant, actor, reason, digest,
                grant_id or "",
            )
            raise ApprovalRequired(tool, policy.approval_class, digest, reason)
        self._audit(
            "allowed", tool, policy.approval_class, tenant, actor, "approved", digest, grant.id,
        )
        return PolicyDecision(
            True, policy.adapter, tool, policy.approval_class, digest, "approved", grant.id,
        )

    def record_call(
        self, *, tenant_id: str | int, tool: str, params: Mapping[str, Any],
        outcome: str, reason: str, actor: str = "",
    ) -> ToolPolicy:
        """Record a decision another layer made, after resolving this tool's class.

        For a host that proves an approval its own way (an MCP token, an existing
        approval row) but still wants the policy's class for the tool and its
        audit trail. The tool must be one the policy can classify; an unknown
        tool is refused rather than recorded.
        """
        if outcome not in ("allowed", "blocked"):
            raise PolicyError(f"{outcome}: not a recorded outcome")
        policy = self.policy_for(tool)
        digest = params_digest(params)
        self._audit(outcome, tool, policy.approval_class, str(tenant_id), actor, reason, digest)
        return policy

    def _take_grant(
        self, *, grant_id: str, tenant: str, tool: str, digest: str,
        approval_class: str, now: float,
    ) -> tuple[ApprovalGrant, str | None]:
        """Validate and consume one grant in a single locked step."""
        if not grant_id:
            return _NO_GRANT, "approval_required"
        with self._lock:
            # Look the grant up before pruning so a caller that is late learns
            # it expired rather than that it never existed.
            grant = self._grants.get(grant_id)
            reason = _grant_problem(grant, tenant, tool, digest, approval_class, now)
            if grant is not None and reason in ("expired_grant", "used_grant"):
                del self._grants[grant.id]
            self._prune(now)
            if reason is not None or grant is None:
                return _NO_GRANT, reason or "unknown_grant"
            if grant.single_use:
                grant.used_at = now
            return grant, None

    # -- internals ------------------------------------------------------
    def _prune(self, now: float) -> None:
        expired = [key for key, grant in self._grants.items() if grant.expires_at <= now]
        for key in expired:
            del self._grants[key]
        overflow = len(self._grants) - self.max_grants
        if overflow > 0:
            oldest = sorted(self._grants.values(), key=lambda grant: grant.issued_at)[:overflow]
            for grant in oldest:
                del self._grants[grant.id]

    def _audit(
        self, outcome: str, tool: str, approval_class: str, tenant: str, actor: str,
        reason: str, digest: str = "", grant_id: str = "",
    ) -> None:
        self.audit.record(AuditRecord(
            outcome=outcome,
            tool=tool,
            approval_class=approval_class,
            tenant_id=tenant,
            actor=actor,
            reason=reason,
            params_digest=digest,
            grant_id=grant_id,
            ts=self._clock(),
        ))


_NO_GRANT = ApprovalGrant(
    id="", request_id="", tenant_id="", tool="", approval_class="", params_digest="",
    issued_by="", issued_at=0.0, expires_at=0.0,
)


def _grant_problem(
    grant: ApprovalGrant | None, tenant: str, tool: str, digest: str,
    approval_class: str, now: float,
) -> str | None:
    if grant is None:
        return "unknown_grant"
    if grant.consumed:
        return "used_grant"
    if grant.expires_at <= now:
        return "expired_grant"
    if grant.tenant_id != tenant:
        return "tenant_mismatch"
    if grant.tool != tool:
        return "tool_mismatch"
    if grant.params_digest != digest:
        return "digest_mismatch"
    if not approval_covers(grant.approval_class, approval_class):
        return "insufficient_class"
    return None


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(8)}"
