"""The MCP surface of the approval policy.

An MCP host does two things with the adapters: it lists their tools, and it
runs one when a client asks. This module is the part that must not be skipped
between the two. The listing says which tools need approval, and the call
refuses a write or paid tool until the tenant has approved that exact call,
with the refusal and every allow written to the audit sink.

A host that mounts an MCP server wires ``tools_list()`` to ``tools/list`` and
``call()`` to ``tools/call``. Nothing else in the server needs to know which
tools cost money.
"""
from __future__ import annotations

from typing import Any, Mapping

from ..adapters import get_adapter
from ..adapters.base import AdapterResult
from .audit import AuditSink
from .engine import (
    READ,
    ApprovalPolicy,
    ApprovalRequest,
    PolicyDecision,
    PolicyError,
    ToolPolicy,
    UnknownTool,
)


class McpToolGate:
    """``tools/list`` and ``tools/call`` for adapter tools, approval enforced."""

    def __init__(self, policy: ApprovalPolicy | None = None, *, audit: AuditSink | None = None) -> None:
        self.policy = policy if policy is not None else ApprovalPolicy(audit=audit)

    # -- listing --------------------------------------------------------
    def tools(self) -> list[dict[str, Any]]:
        """Every adapter tool with the approval class it runs under."""
        return [
            {
                "name": policy.tool,
                "description": policy.description,
                "input_schema": dict(policy.input_schema),
                "approval_class": policy.approval_class,
                "approval_required": policy.approval_required,
            }
            for policy in sorted(self.policy.registry().values(), key=lambda item: item.tool)
        ]

    def tools_list(self) -> dict[str, list[dict[str, Any]]]:
        """The ``tools/list`` result body."""
        return {"tools": self.tools()}

    def tool(self, name: str) -> ToolPolicy:
        """One listed tool, or raise ``UnknownTool``."""
        return self.policy.policy_for(name)

    # -- calls ----------------------------------------------------------
    def call(
        self, *, tenant_id: str | int, tool: str, arguments: Mapping[str, Any],
        grant_id: str | None = None, actor: str = "mcp",
    ) -> AdapterResult:
        """Authorise one call and run it on the adapter.

        A read runs immediately. A write or paid call without a matching grant
        raises ``ApprovalRequired`` and nothing is sent to the provider.
        """
        if not isinstance(arguments, Mapping):
            raise PolicyError("arguments must be an object")
        decision: PolicyDecision = self.policy.authorize(
            tenant_id=tenant_id, tool=tool, params=arguments, grant_id=grant_id, actor=actor,
        )
        adapter = get_adapter(decision.adapter)
        if adapter is None:
            raise UnknownTool(f"{tool}: adapter {decision.adapter!r} is not registered")
        return adapter.execute(tool, dict(arguments))

    # -- approvals ------------------------------------------------------
    def request_approval(
        self, *, tenant_id: str | int, tool: str, arguments: Mapping[str, Any],
        requested_by: str = "",
    ) -> ApprovalRequest:
        """Open the approval request a blocked write or paid call needs."""
        if not isinstance(arguments, Mapping):
            raise PolicyError("arguments must be an object")
        return self.policy.request(
            tenant_id=tenant_id, tool=tool, params=arguments, requested_by=requested_by,
        )

    def approval_required(self, tool: str) -> bool:
        """Whether this tool needs an approval before it may run."""
        return self.policy.policy_for(tool).approval_class != READ
