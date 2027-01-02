"""JSON-RPC 2.0 MCP server over the integration adapter registry.

Methods
    ``initialize``        handshake: protocol version, tool capability, server name
    ``tools/list``        every adapter tool, with its input schema and approval class
    ``tools/schema``      one tool's input schema, approval class and adapter
    ``tools/call``        run one tool through its adapter
    ``ping``              liveness, no side effects

A read tool runs directly. A write or paid tool needs an approval grant for
the exact call (see :mod:`.approvals`); without one the call is refused with
JSON-RPC error ``-32002`` and the adapter is never invoked. A tool that runs
and fails reports that in the MCP result (``isError``) rather than as a
protocol error, so the client sees the provider's answer.

Credentials stay in the process environment: the adapters read them through
``Adapter.secret``, and this server publishes only the variable names that
come with the manifest. No request arguments, no grant and no provider
response is ever logged - one line per call carries the tool, its class, the
status and the latency.
"""
from __future__ import annotations

import json
import logging
import time
from functools import lru_cache
from typing import Any, Mapping

from ..adapters import get_adapter
from ..adapters.base import IntegrationError
from ..adapters.manifest import all_manifests
from ..policy import ApprovalPolicy, UnknownTool
from .approvals import GATED_CLASSES, ApprovalGate, ApprovalRequired

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = "2025-06-18"
SERVER_NAME = "agent-os-integrations"
SERVER_VERSION = "0.1.0"

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
APPROVAL_REQUIRED = -32002

_NOTIFICATIONS = frozenset({"notifications/initialized", "notifications/cancelled"})


class McpError(Exception):
    """A protocol-level failure, carried back as a JSON-RPC error object."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


@lru_cache(maxsize=1)
def tool_index() -> dict[str, dict[str, Any]]:
    """Every adapter tool the manifests publish, keyed by its exact name."""
    index: dict[str, dict[str, Any]] = {}
    for manifest in all_manifests():
        for tool in manifest["tools"]:
            index[tool["name"]] = {
                "name": tool["name"],
                "description": tool["description"],
                "input_schema": tool["input_schema"],
                "approval_class": tool["approval_class"],
                "adapter": manifest["key"],
            }
    return index


def _error(request_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def _tool_result(payload: dict[str, Any], *, is_error: bool) -> dict[str, Any]:
    return {
        "content": [{
            "type": "text",
            "text": json.dumps(payload, default=str, ensure_ascii=False, sort_keys=True),
        }],
        "structuredContent": payload,
        "isError": bool(is_error),
    }


class McpServer:
    """One tenant's view of the adapter tools over JSON-RPC."""

    def __init__(self, tenant_id: int = 0, gate: ApprovalGate | None = None,
                 policy: ApprovalPolicy | None = None) -> None:
        self.tenant_id = int(tenant_id)
        self.gate = gate if gate is not None else ApprovalGate.from_env()
        # The policy supplies the tool's approval class and keeps the audit row
        # for every gated call; the token above stays the proof of approval.
        self.policy = policy if policy is not None else ApprovalPolicy()

    # -- transport ---------------------------------------------------------

    def handle(self, payload: Any) -> Any:
        """Answer one JSON-RPC request, a batch of them, or a notification."""
        if isinstance(payload, list):
            if not payload:
                return _error(None, INVALID_REQUEST, "empty batch")
            answers = [answer for answer in
                       (self._handle_one(item) for item in payload)
                       if answer is not None]
            return answers or None
        return self._handle_one(payload)

    def _handle_one(self, request: Any) -> Any:
        if not isinstance(request, Mapping):
            return _error(None, INVALID_REQUEST, "request must be a JSON object")
        request_id = request.get("id")
        method = request.get("method")
        if request.get("jsonrpc") != "2.0" or not isinstance(method, str) or not method:
            return _error(request_id, INVALID_REQUEST, "invalid JSON-RPC request")
        params = request.get("params")
        if params is None:
            params = {}
        if not isinstance(params, Mapping):
            return _error(request_id, INVALID_PARAMS, "params must be an object")
        notification = "id" not in request
        try:
            result = self._dispatch(method, params)
        except McpError as error:
            return None if notification else _error(
                request_id, error.code, error.message, error.data)
        except Exception as error:  # never echo the message: it can hold a payload
            logger.error("mcp %s failed: %s", method, type(error).__name__)
            return None if notification else _error(
                request_id, INTERNAL_ERROR, "internal error")
        if notification:
            return None
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _dispatch(self, method: str, params: Mapping[str, Any]) -> Any:
        if method == "initialize":
            return self._initialize()
        if method in _NOTIFICATIONS or method == "ping":
            return {}
        if method == "tools/list":
            return self._list_tools()
        if method == "tools/schema":
            return self._tool_schema(params)
        if method == "tools/call":
            return self._call_tool(params)
        raise McpError(METHOD_NOT_FOUND, f"unknown method: {method}")

    # -- methods -----------------------------------------------------------

    def _initialize(self) -> dict[str, Any]:
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": (
                "Integration adapter tools for this tenant. Read tools run "
                "directly; write and paid tools need an approval token for the "
                "exact call."),
        }

    def _list_tools(self) -> dict[str, Any]:
        return {"tools": [self._public_tool(entry)
                          for entry in sorted(tool_index().values(),
                                              key=lambda entry: entry["name"])]}

    def _tool_schema(self, params: Mapping[str, Any]) -> dict[str, Any]:
        entry = self._entry(params.get("name"))
        return {
            "name": entry["name"],
            "description": entry["description"],
            "inputSchema": entry["input_schema"],
            "approvalClass": entry["approval_class"],
            "adapter": entry["adapter"],
        }

    def _call_tool(self, params: Mapping[str, Any]) -> dict[str, Any]:
        entry = self._entry(params.get("name"))
        name = entry["name"]
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, Mapping):
            raise McpError(INVALID_PARAMS, "arguments must be an object")
        arguments = dict(arguments)
        if entry["approval_class"] in GATED_CLASSES:
            try:
                self.gate.require(name, self.tenant_id, arguments,
                                  _approval_token(params.get("_meta")))
            except ApprovalRequired as error:
                self._record_policy(name, arguments, "blocked", str(error))
                raise McpError(APPROVAL_REQUIRED, str(error), {
                    "tool": name, "approvalClass": entry["approval_class"],
                }) from None
            self._record_policy(name, arguments, "allowed", "approved")
        adapter = get_adapter(entry["adapter"])
        started = time.perf_counter()
        try:
            result = adapter.execute(name, arguments)
        except IntegrationError as error:
            self._record(name, entry["approval_class"], "error", started)
            return _tool_result(
                {"error": type(error).__name__, "message": str(error)}, is_error=True)
        self._record(name, entry["approval_class"], "ok", started)
        return _tool_result({
            "ok": result.ok,
            "provider": result.provider,
            "action": result.action,
            "reference": result.reference,
            "data": result.raw,
        }, is_error=not result.ok)

    # -- helpers -----------------------------------------------------------

    def _record_policy(self, name: str, arguments: Mapping[str, Any],
                       outcome: str, reason: str) -> None:
        """Put the policy's class and audit row on a gated call.

        A tool the policy cannot classify is refused here rather than run: the
        manifests are the one place a class comes from, and a tool missing from
        them has no approval class at all.
        """
        try:
            self.policy.record_call(
                tenant_id=self.tenant_id, tool=name, params=arguments,
                outcome=outcome, reason=reason, actor="mcp",
            )
        except UnknownTool:
            raise McpError(APPROVAL_REQUIRED, f"approval required: {name} has no approval class", {
                "tool": name,
            }) from None

    def _entry(self, name: Any) -> dict[str, Any]:
        if not isinstance(name, str) or not name:
            raise McpError(INVALID_PARAMS, "name is required")
        entry = tool_index().get(name)
        if entry is None:
            raise McpError(INVALID_PARAMS, f"unknown tool: {name}")
        return entry

    @staticmethod
    def _public_tool(entry: dict[str, Any]) -> dict[str, Any]:
        read_only = entry["approval_class"] == "read"
        return {
            "name": entry["name"],
            "description": entry["description"],
            "inputSchema": entry["input_schema"],
            "annotations": {
                "readOnlyHint": read_only,
                "destructiveHint": not read_only,
                "idempotentHint": read_only,
                "openWorldHint": True,
            },
            "_meta": {
                "adapter": entry["adapter"],
                "approvalClass": entry["approval_class"],
            },
        }

    @staticmethod
    def _record(tool: str, approval_class: str, status: str, started: float) -> None:
        logger.info(
            "mcp tools/call tool=%s approval_class=%s status=%s latency_ms=%.1f",
            tool, approval_class, status, (time.perf_counter() - started) * 1000.0)


def _approval_token(meta: Any) -> Any:
    if not isinstance(meta, Mapping):
        return None
    return meta.get("approval_token")


def handle_request(payload: Any, tenant_id: int = 0,
                   gate: ApprovalGate | None = None,
                   policy: ApprovalPolicy | None = None) -> Any:
    """Answer one JSON-RPC payload for ``tenant_id``."""
    return McpServer(tenant_id=tenant_id, gate=gate, policy=policy).handle(payload)
