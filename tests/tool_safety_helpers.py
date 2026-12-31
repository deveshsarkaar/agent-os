"""Shared seeding for tool-safety tests: fresh in-memory DB per test."""
import json
import uuid

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import models  # noqa: F401  (register core mappers)
from app.db import Base
from app.models import Agent, AgentPermission, Approval, Tenant, Tool
from app.models import ToolAction, WorkflowRun
from app.tool_safety import mcp_registry  # noqa: F401  (register MCP tables)


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)()


def seed_tenant_agent(db, department="leads"):
    suffix = uuid.uuid4().hex[:10]
    tenant = Tenant(slug=f"t-{suffix}", name="Tenant")
    db.add(tenant)
    db.flush()
    agent = Agent(tenant_id=tenant.id, name="Agent", department=department)
    db.add(agent)
    db.flush()
    db.commit()
    return tenant, agent


def seed_tool(db, key, action, *, requires_approval=False, is_write=True):
    tool = Tool(key=key, vendor="Test", name=key,
                integration_method="native", mcp_status="available")
    db.add(tool)
    db.flush()
    tool_action = ToolAction(tool_id=tool.id, action=action,
                             is_write=is_write,
                             requires_approval=requires_approval)
    db.add(tool_action)
    db.commit()
    return tool, tool_action


def grant(db, tenant_id, agent_id, action_id):
    db.add(AgentPermission(tenant_id=tenant_id, agent_id=agent_id,
                           action_id=action_id))
    db.commit()


def seed_approval(db, tenant_id, *, tool, action, agent_id,
                  status="approved"):
    run = WorkflowRun(tenant_id=tenant_id, workflow_key="test",
                      idempotency_key=uuid.uuid4().hex, status="running")
    db.add(run)
    db.flush()
    approval = Approval(
        tenant_id=tenant_id, run_id=run.id, status=status,
        reason=json.dumps({"step": "send", "payload": {
            "tool": tool, "action": action, "agent_id": agent_id}}))
    db.add(approval)
    db.commit()
    return approval
