"""Action allowlist enforcement (M3).

``app.tooling`` seeds Tool/ToolAction/AgentPermission rows and the
office view reads them, but until now nothing consulted them before a
tool ran -- the allowlist was a label.  ``authorize_tool`` is the
consultation: deny-by-default, scoped to (tenant, agent), and
approval-required actions stay blocked until an approved, *bound*
approval is presented.

An approval is bound when its reason metadata names exactly this
tool, action and agent (``{"tool": ..., "action": ..., "agent_id":
...}``, either at the top level or inside the approvals service's
``payload`` object).  A generic approved row, another tenant's
approval, a pending approval, or an approval for a different action
never authorises a call.  Approvals are single-use: the gateway
consumes one when the call proceeds, so a replayed approval id is
denied.

Outbound actions are deny-by-default (2F): a write action whose verb
sends something to a customer or the public (``send`` / ``publish`` /
``outbound`` / ``reply`` -- WhatsApp/email send, post publish, outbound
call, comment/ticket reply) always requires a bound approval, even if
a stale catalogue row still says ``requires_approval=False``.  The
catalogue in ``app.tooling`` declares the same flags, and seeding
upgrades existing rows, but policy here does not trust the row alone.
Internal writes (``deal.update``, ``stock.update``, ``event.create``)
keep their declared flag.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Agent, AgentPermission, Approval, Tool, ToolAction


class ToolDenied(Exception):
    """A tool call was refused before execution.  Carries a code only."""

    def __init__(self, reason: str, *, tool_key: str = "", action: str = "") -> None:
        self.reason = reason
        self.tool_key = tool_key
        self.action = action
        super().__init__(f"tool call denied: {reason}")


OUTBOUND_VERBS = frozenset({"send", "publish", "outbound", "reply"})


def is_outbound_action(action: str, is_write: bool) -> bool:
    """True for write actions that reach a customer/public channel."""
    verb = str(action or "").rsplit(".", 1)[-1].strip().lower()
    return bool(is_write) and verb in OUTBOUND_VERBS


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str  # "allowed" or a stable denial code
    requires_approval: bool = False
    approval_id: Optional[int] = None
    outbound: bool = False


def _approval_binding(approval: Approval) -> dict[str, Any]:
    try:
        meta = json.loads(approval.reason or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(meta, dict):
        return {}
    payload = meta.get("payload")
    if isinstance(payload, dict) and ("tool" in payload or "action" in payload):
        return payload
    return meta


def check_approval(db: Session, *, tenant_id: int, agent_id: int,
                   tool_key: str, action: str,
                   approval_id: Optional[int]) -> Decision:
    """Validate a presented approval for one exact call.

    Cross-tenant approvals are indistinguishable from missing ones.
    """
    if approval_id is None:
        return Decision(False, "approval_required", requires_approval=True)
    approval = db.scalar(select(Approval).where(
        Approval.id == approval_id, Approval.tenant_id == tenant_id))
    if approval is None:
        return Decision(False, "approval_not_found", requires_approval=True)
    if approval.status != "approved":
        return Decision(False, "approval_not_approved", requires_approval=True)
    binding = _approval_binding(approval)
    if binding.get("consumed"):
        return Decision(False, "approval_already_used", requires_approval=True)
    if (binding.get("tool") != tool_key or binding.get("action") != action
            or binding.get("agent_id") != agent_id):
        return Decision(False, "approval_not_bound", requires_approval=True)
    return Decision(True, "allowed", requires_approval=True,
                    approval_id=approval.id)


def consume_approval(db: Session, approval_id: int) -> None:
    """Mark an approval used.  Called by the gateway as the call
    proceeds, before the executor runs, so a crash or a replay cannot
    spend the same approval twice."""
    approval = db.get(Approval, approval_id)
    if approval is None:
        return
    try:
        meta = json.loads(approval.reason or "{}")
    except (TypeError, ValueError):
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    payload = meta.get("payload")
    if isinstance(payload, dict) and ("tool" in payload or "action" in payload):
        payload["consumed"] = True
    else:
        meta["consumed"] = True
    approval.reason = json.dumps(meta)
    db.flush()


def authorize_tool(db: Session, *, tenant_id: int, agent_id: int,
                   tool_key: str, action: str,
                   approval_id: Optional[int] = None) -> Decision:
    """Deny-by-default authorisation for one tool call.

    Every check must pass: the agent belongs to the tenant, the tool
    and action exist in the catalogue, an AgentPermission row grants
    this agent this action in this tenant, and -- for
    approval-required actions -- a bound approval is presented.
    """
    agent = db.scalar(select(Agent).where(
        Agent.id == agent_id, Agent.tenant_id == tenant_id))
    if agent is None:
        return Decision(False, "agent_not_in_tenant")
    tool = db.scalar(select(Tool).where(Tool.key == tool_key))
    if tool is None:
        return Decision(False, "unknown_tool")
    tool_action = db.scalar(select(ToolAction).where(
        ToolAction.tool_id == tool.id, ToolAction.action == action))
    if tool_action is None:
        return Decision(False, "unknown_action")
    outbound = is_outbound_action(action, bool(tool_action.is_write))
    # Deny-by-default for outbound: approval is required even when a
    # stale catalogue row declares requires_approval=False.
    needs_approval = bool(tool_action.requires_approval) or outbound
    permission = db.scalar(select(AgentPermission).where(
        AgentPermission.tenant_id == tenant_id,
        AgentPermission.agent_id == agent_id,
        AgentPermission.action_id == tool_action.id))
    if permission is None:
        return Decision(False, "not_allowlisted",
                        requires_approval=needs_approval, outbound=outbound)
    if needs_approval:
        decision = check_approval(db, tenant_id=tenant_id, agent_id=agent_id,
                                  tool_key=tool_key, action=action,
                                  approval_id=approval_id)
        return Decision(decision.allowed, decision.reason,
                        requires_approval=True,
                        approval_id=decision.approval_id, outbound=outbound)
    return Decision(True, "allowed", outbound=outbound)


__all__ = ["OUTBOUND_VERBS", "Decision", "ToolDenied", "authorize_tool",
           "check_approval", "consume_approval", "is_outbound_action"]
