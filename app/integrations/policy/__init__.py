"""Approval policy for adapter tools.

``read`` tools run on their own; ``write`` and ``paid`` tools run only against
a grant that names the tenant, the tool and the arguments, and every decision
leaves an audit row. ``McpToolGate`` is the surface an MCP server mounts.
"""
from .audit import AuditRecord, CallbackAuditSink, InMemoryAuditLog, rows_for_tool
from .engine import (
    PAID,
    READ,
    REASONS,
    WRITE,
    ApprovalGrant,
    ApprovalPolicy,
    ApprovalRequest,
    ApprovalRequired,
    PolicyDecision,
    PolicyError,
    ToolPolicy,
    UnknownTool,
    approval_class_of,
    approval_covers,
    load_tool_policies,
    params_digest,
    refresh_tool_policies,
    tool_policies,
    tool_policy,
)
from .mcp import McpToolGate

__all__ = [
    "PAID", "READ", "REASONS", "WRITE",
    "ApprovalGrant", "ApprovalPolicy", "ApprovalRequest", "ApprovalRequired",
    "AuditRecord", "CallbackAuditSink", "InMemoryAuditLog",
    "McpToolGate", "PolicyDecision", "PolicyError", "ToolPolicy", "UnknownTool",
    "approval_class_of", "approval_covers", "load_tool_policies", "params_digest",
    "refresh_tool_policies", "rows_for_tool", "tool_policies", "tool_policy",
]
