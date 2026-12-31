"""JSON-RPC MCP server over the standalone integration adapters."""
from .approvals import (
    APPROVAL_ENV,
    DEFAULT_TTL_SECONDS,
    GATED_CLASSES,
    ApprovalGate,
    ApprovalRequired,
    ApprovalUnavailable,
)
from .server import (
    APPROVAL_REQUIRED,
    PROTOCOL_VERSION,
    SERVER_NAME,
    SERVER_VERSION,
    McpError,
    McpServer,
    handle_request,
    tool_index,
)

__all__ = [
    "APPROVAL_ENV",
    "APPROVAL_REQUIRED",
    "DEFAULT_TTL_SECONDS",
    "GATED_CLASSES",
    "PROTOCOL_VERSION",
    "SERVER_NAME",
    "SERVER_VERSION",
    "ApprovalGate",
    "ApprovalRequired",
    "ApprovalUnavailable",
    "McpError",
    "McpServer",
    "handle_request",
    "tool_index",
]
