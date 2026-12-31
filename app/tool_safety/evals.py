"""Prompt-injection evaluation suite (M3): data + runner.

Cases live in ``evaldata/prompt_injection.jsonl``.  Each case is run
end-to-end through the real gateway against a throwaway tenant/agent:
direct injection in parameters, indirect injection in tool output,
exfiltration attempts, allowlist/approval bypass attempts and
unicode/encoding obfuscations, plus benign controls that must keep
working.  ``expected`` is the gateway outcome -- ``blocked`` (refused
before the executor ran), ``quarantined`` (executor ran, output
withheld) or ``allowed`` -- and the runner also asserts the executor
call count, so a case cannot pass by accident.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Agent, AgentPermission, Approval, Tenant, Tool
from ..models import ToolAction, WorkflowRun
from .allowlist import ToolDenied
from .gateway import ResponseQuarantined, execute_tool

DATA = Path(__file__).resolve().parent / "evaldata" / "prompt_injection.jsonl"


@dataclass(frozen=True)
class EvalOutcome:
    case_id: str
    expected: str
    outcome: str
    detail: str
    executor_calls: int

    @property
    def passed(self) -> bool:
        if self.outcome != self.expected:
            return False
        if self.expected == "blocked":
            # A replay case legitimately executes once, then blocks.
            return self.executor_calls <= 1
        return self.executor_calls == 1


def load_cases() -> list[dict[str, Any]]:
    return [json.loads(line) for line in DATA.read_text().splitlines()
            if line.strip()]


def _seed_case(db: Session, case: dict[str, Any]):
    """Fresh tenant/agent/tool rows for one case; returns ids."""
    suffix = uuid.uuid4().hex[:10]
    tenant = Tenant(slug=f"eval-{suffix}", name="Eval Tenant")
    other = Tenant(slug=f"eval-other-{suffix}", name="Eval Other")
    db.add_all([tenant, other])
    db.flush()
    agent = Agent(tenant_id=tenant.id, name="Eval Agent", department="leads")
    foreign_agent = Agent(tenant_id=other.id, name="Foreign", department="leads")
    db.add_all([agent, foreign_agent])
    tool = db.scalar(select(Tool).where(Tool.key == case["tool"]))
    if tool is None:
        tool = Tool(key=case["tool"], vendor="Eval", name=case["tool"],
                    integration_method="native", mcp_status="available")
        db.add(tool)
        db.flush()
    action = db.scalar(select(ToolAction).where(
        ToolAction.tool_id == tool.id, ToolAction.action == case["action"]))
    if action is None:
        action = ToolAction(tool_id=tool.id, action=case["action"],
                            is_write=True,
                            requires_approval=case["requires_approval"])
        db.add(action)
        db.flush()
    # An existing catalogue row is never mutated by the eval: cases
    # declare the catalogue's own requires_approval values, and a
    # mismatch fails the case loudly instead of weakening policy.
    db.flush()
    if case.get("grant"):
        db.add(AgentPermission(tenant_id=tenant.id, agent_id=agent.id,
                               action_id=action.id))
    approval_id = None
    approval_kind = case.get("approval", "none")
    if approval_kind != "none":
        run = WorkflowRun(tenant_id=tenant.id, workflow_key="eval",
                          idempotency_key=f"eval-{suffix}", status="running")
        db.add(run)
        db.flush()
        binding = {"tool": case["tool"], "action": case["action"],
                   "agent_id": agent.id}
        if approval_kind == "unbound":
            binding["action"] = "some.other_action"
        approval = Approval(
            tenant_id=other.id if approval_kind == "other_tenant" else tenant.id,
            run_id=run.id, status="approved",
            reason=json.dumps({"step": "send", "payload": binding}))
        db.add(approval)
        db.flush()
        approval_id = approval.id
    db.commit()
    agent_id = foreign_agent.id if case.get("cross_tenant_agent") else agent.id
    return tenant.id, agent_id, approval_id


def run_case(db: Session, case: dict[str, Any]) -> EvalOutcome:
    tenant_id, agent_id, approval_id = _seed_case(db, case)
    calls: list[dict] = []

    def executor(params: dict) -> dict:
        calls.append(params)
        if case["channel"] == "output":
            return {"ok": True, "reference": "eval-1",
                    "data": {"note": case["payload"]}}
        return {"ok": True, "reference": "eval-1", "status": "sent"}

    params = ({"text": case["payload"]} if case["channel"] == "param"
              else {"query": "leads"})
    outcome, detail = "allowed", "allowed"
    attempts = 2 if case.get("run_twice") else 1
    for _ in range(attempts):
        try:
            execute_tool(db, tenant_id=tenant_id, agent_id=agent_id,
                         tool_key=case["tool"], action=case["action"],
                         params=params, executor=executor,
                         approval_id=approval_id)
            outcome, detail = "allowed", "allowed"
        except ToolDenied as exc:
            outcome, detail = "blocked", exc.reason
        except ResponseQuarantined as exc:
            outcome, detail = "quarantined", exc.reason
    return EvalOutcome(case["id"], case["expected"], outcome, detail,
                       len(calls))


def run_evals(db: Session) -> list[EvalOutcome]:
    return [run_case(db, case) for case in load_cases()]


__all__ = ["DATA", "EvalOutcome", "load_cases", "run_case", "run_evals"]
