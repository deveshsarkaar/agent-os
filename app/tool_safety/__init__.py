"""Tool safety + MCP registry (M3).

- ``schemas``: declared connector-response contracts; malformed,
  oversized or secret-bearing responses are quarantined.
- ``allowlist``: deny-by-default action authorisation actually
  consulted before execution, with bound single-use approvals.
- ``injection``: prompt-injection tripwire for params and output.
- ``gateway``: the one execution path combining all of the above.
- ``mcp_registry``: tenant-scoped MCP server registry + per-server
  tool allowlists (policy only; no live connections, no credentials).
- ``evals``: the prompt-injection evaluation suite and its runner.
"""
from .allowlist import Decision, ToolDenied, authorize_tool
from .gateway import ResponseQuarantined, ToolExecutionError, execute_tool
from .injection import ScanResult, scan_text, scan_value
from .schemas import (
    FieldSpec,
    ResponseSchema,
    ValidationResult,
    register_response_schema,
    validate_response,
)

__all__ = [
    "Decision", "FieldSpec", "ResponseQuarantined", "ResponseSchema",
    "ScanResult", "ToolDenied", "ToolExecutionError", "ValidationResult",
    "authorize_tool", "execute_tool", "register_response_schema",
    "scan_text", "scan_value", "validate_response",
]
