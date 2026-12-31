"""The tool execution gateway (M3): the one path a tool call takes.

Order of operations, all before anything reaches an agent:

1. **Allowlist** -- ``authorize_tool`` (deny-by-default, tenant/agent
   scoped, approval-required actions blocked without a bound,
   single-use approval).
2. **Parameter scan** -- injection shapes in the parameters (often
   copied from untrusted customer text) block the call.
3. **Execute** -- the caller's executor runs only now.  Executor
   failures are re-raised as a bare code; provider error text, which
   can echo credentials, never propagates.
4. **Response schema** -- the result must match the declared
   (connector, action) schema or it is quarantined.
5. **Output scan** -- injection shapes in tool output quarantine the
   result instead of feeding it to the agent as context.

Every outcome writes a tenant-scoped AuditEvent carrying codes only
-- no parameter or payload values.  Nothing in the codebase called
provider adapters before this ticket; callers wiring one up must go
through here (and seed the allowlist rows + declare a response
schema first, or the call is denied/quarantined by default).
"""
from __future__ import annotations

import json
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from ..models import AuditEvent
from .allowlist import ToolDenied, authorize_tool, consume_approval
from .injection import scan_value
from .schemas import SchemaError, validate_response


class ResponseQuarantined(Exception):
    """A tool ran but its output must not reach the agent."""

    def __init__(self, reason: str, *,
                 errors: tuple[SchemaError, ...] = (),
                 categories: tuple[str, ...] = ()) -> None:
        self.reason = reason
        self.errors = errors
        self.categories = categories
        super().__init__(f"tool response quarantined: {reason}")


class ToolExecutionError(Exception):
    """The executor failed; provider detail is deliberately dropped."""


def _audit(db: Session, tenant_id: int, agent_id: int, outcome: str,
           tool_key: str, action: str, meta: dict[str, Any]) -> None:
    db.add(AuditEvent(
        tenant_id=tenant_id, actor=f"agent:{agent_id}",
        action=f"tool_safety.{outcome}", target=f"{tool_key}:{action}",
        meta=json.dumps(meta)))
    db.commit()


def execute_tool(db: Session, *, tenant_id: int, agent_id: int,
                 tool_key: str, action: str, params: dict,
                 executor: Callable[[dict], Any],
                 approval_id: Optional[int] = None) -> dict:
    """Run one tool call through every safety gate, or refuse it.

    ``executor`` receives the params and returns a response dict, or
    an adapter-style result object with ``provider``/``action``/``raw``
    attributes (``app.integrations.adapters.base.AdapterResult``);
    a result whose identity does not match the authorised call is
    quarantined.
    """
    if not isinstance(params, dict):
        raise ToolDenied("params_not_object", tool_key=tool_key, action=action)

    decision = authorize_tool(db, tenant_id=tenant_id, agent_id=agent_id,
                              tool_key=tool_key, action=action,
                              approval_id=approval_id)
    if not decision.allowed:
        _audit(db, tenant_id, agent_id, "deny", tool_key, action,
               {"reason": decision.reason})
        raise ToolDenied(decision.reason, tool_key=tool_key, action=action)

    scan = scan_value(params)
    if scan.flagged:
        _audit(db, tenant_id, agent_id, "deny", tool_key, action,
               {"reason": "prompt_injection_in_params",
                "categories": list(scan.categories)})
        raise ToolDenied("prompt_injection_in_params",
                         tool_key=tool_key, action=action)

    if decision.requires_approval and decision.approval_id is not None:
        consume_approval(db, decision.approval_id)
        db.commit()

    try:
        result = executor(params)
    except Exception:  # noqa: BLE001 - provider text may echo secrets
        _audit(db, tenant_id, agent_id, "error", tool_key, action,
               {"reason": "execution_failed"})
        raise ToolExecutionError(f"{tool_key}: execution failed") from None

    if isinstance(result, dict):
        payload = result
    elif hasattr(result, "raw") and hasattr(result, "provider"):
        if result.provider != tool_key or getattr(result, "action", None) != action:
            _audit(db, tenant_id, agent_id, "quarantine", tool_key, action,
                   {"reason": "result_identity_mismatch"})
            raise ResponseQuarantined("result_identity_mismatch")
        payload = result.raw
    else:
        payload = result  # schema validation rejects non-objects

    validation = validate_response(tool_key, action, payload)
    if not validation.ok:
        _audit(db, tenant_id, agent_id, "quarantine", tool_key, action,
               {"reason": "response_schema_violation",
                "codes": list(validation.codes)})
        raise ResponseQuarantined("response_schema_violation",
                                  errors=validation.errors)

    output_scan = scan_value(payload)
    if output_scan.flagged:
        _audit(db, tenant_id, agent_id, "quarantine", tool_key, action,
               {"reason": "prompt_injection_in_output",
                "categories": list(output_scan.categories)})
        raise ResponseQuarantined("prompt_injection_in_output",
                                  categories=output_scan.categories)

    _audit(db, tenant_id, agent_id, "allow", tool_key, action,
           {"requires_approval": decision.requires_approval})
    return payload


__all__ = ["ResponseQuarantined", "ToolExecutionError", "execute_tool"]
