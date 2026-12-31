"""Tool catalogue and per-agent permissions.

The office view must show what each agent can actually touch. Permissions are rows, not
labels: an agent only sees a tool when an AgentPermission exists for that action.
"""
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Agent, AgentPermission, Tool, ToolAction

TOOL_CATALOG: List[Dict[str, object]] = [
    {"key": "whatsapp", "vendor": "Meta", "name": "WhatsApp Cloud API", "method": "api",
     "actions": [("message.send", True, True), ("message.receive", False, False)]},
    {"key": "gmail", "vendor": "Google", "name": "Gmail", "method": "oauth",
     "actions": [("email.send", True, True), ("email.read", False, False)]},
    {"key": "calendar", "vendor": "Google", "name": "Google Calendar", "method": "oauth",
     "actions": [("event.create", True, False), ("event.read", False, False)]},
    {"key": "crm", "vendor": "Internal", "name": "CRM", "method": "native",
     "actions": [("lead.create", False, False), ("deal.update", True, False)]},
    {"key": "portal", "vendor": "99acres / MagicBricks", "name": "Portal lead reader", "method": "scraper",
     "actions": [("lead.read", False, False)]},
    {"key": "voice", "vendor": "Twilio", "name": "Outbound calling", "method": "api",
     "actions": [("call.outbound", True, True)]},
    {"key": "meta_ads", "vendor": "Meta", "name": "Meta Ads", "method": "api",
     "actions": [("campaign.update", True, True)]},
    {"key": "google_ads", "vendor": "Google", "name": "Google Ads", "method": "api",
     "actions": [("campaign.update", True, True)]},
    {"key": "search_console", "vendor": "Google", "name": "Search Console", "method": "oauth",
     "actions": [("rank.read", False, False)]},
    {"key": "cms", "vendor": "WordPress", "name": "Website CMS", "method": "api",
     "actions": [("post.publish", True, True)]},
    {"key": "instagram", "vendor": "Meta", "name": "Instagram", "method": "api",
     "actions": [("post.publish", True, True), ("comment.reply", True, True)]},
    {"key": "helpdesk", "vendor": "Internal", "name": "Helpdesk", "method": "native",
     "actions": [("ticket.reply", True, True)]},
    {"key": "inventory", "vendor": "Internal", "name": "Inventory", "method": "native",
     "actions": [("stock.update", True, False)]},
]

DEPARTMENT_TOOLS: Dict[str, List[str]] = {
    "leads": ["whatsapp", "portal", "crm"],
    "outreach": ["whatsapp", "gmail", "instagram"],
    "calling": ["voice", "calendar", "crm"],
    "followup": ["whatsapp", "calendar", "crm"],
    "crm": ["crm", "portal"],
    "ads": ["meta_ads", "google_ads"],
    "seo": ["search_console", "cms"],
    "content": ["cms", "instagram"],
    "design": ["cms"],
    "support": ["whatsapp", "helpdesk"],
    "frontdesk": ["calendar", "crm"],
    "scheduling": ["calendar", "whatsapp"],
    "billing": ["crm"],
    "inventory": ["inventory"],
    "site": ["crm"],
    "people": ["gmail", "calendar"],
}


def seed_tools(db: Session) -> None:
    for spec in TOOL_CATALOG:
        tool = db.scalar(select(Tool).where(Tool.key == spec["key"]))
        if tool is None:
            tool = Tool(key=spec["key"], vendor=spec["vendor"], name=spec["name"],
                        integration_method=spec["method"], mcp_status="available")
            db.add(tool)
            db.flush()
        for action, is_write, needs_approval in spec["actions"]:
            existing = db.scalar(select(ToolAction).where(ToolAction.tool_id == tool.id,
                                                         ToolAction.action == action))
            if existing is None:
                db.add(ToolAction(tool_id=tool.id, action=action, is_write=is_write,
                                  requires_approval=needs_approval))
            else:
                # Upgrade stale rows in place (2F): outbound actions that
                # were seeded approval-free must not stay that way. Only
                # ever tighten here -- never loosen a declared approval.
                existing.is_write = bool(is_write)
                existing.requires_approval = bool(
                    existing.requires_approval or needs_approval)
    db.commit()


def grant_permissions(db: Session, tenant_id: int) -> None:
    agents = db.scalars(select(Agent).where(Agent.tenant_id == tenant_id)).all()
    for agent in agents:
        keys = DEPARTMENT_TOOLS.get(agent.department, [])
        for key in keys:
            tool = db.scalar(select(Tool).where(Tool.key == key))
            if tool is None:
                continue
            for action in db.scalars(select(ToolAction).where(ToolAction.tool_id == tool.id)).all():
                exists = db.scalar(select(AgentPermission).where(
                    AgentPermission.tenant_id == tenant_id, AgentPermission.agent_id == agent.id,
                    AgentPermission.action_id == action.id))
                if exists is None:
                    db.add(AgentPermission(tenant_id=tenant_id, agent_id=agent.id, action_id=action.id))
    db.commit()


def tools_for_agent(db: Session, agent: Agent) -> List[str]:
    rows = db.execute(
        select(Tool.key, Tool.name, ToolAction.action)
        .join(ToolAction, ToolAction.tool_id == Tool.id)
        .join(AgentPermission, AgentPermission.action_id == ToolAction.id)
        .where(AgentPermission.agent_id == agent.id)
    ).all()
    names: List[str] = []
    for _key, name, _action in rows:
        if name not in names:
            names.append(name)
    return names
