"""The outreach workflow: real LangGraph, real interrupts, no demo data.

LangGraph is an optional dependency (it is not in requirements.txt), so it
is imported inside build_graph() only: importing this module must never
fail on a host without it. ``workflow`` is built lazily on first access.
"""
from typing import Any, Dict, TypedDict

from .events import bus
from .registry import list_agents, set_status


class OutreachState(TypedDict, total=False):
    tenant_id: str
    thread_id: str
    lead: Dict[str, Any]
    research: str
    score: int
    draft: str
    channel: str
    outcome: str


def _outreach_agent() -> Dict[str, Any]:
    for agent in list_agents():
        if agent["department"] == "outreach":
            return agent
    return list_agents()[0]


async def research_node(state: OutreachState) -> OutreachState:
    lead = state["lead"]
    agent = _outreach_agent()
    task = "Researching " + str(lead.get("company", "the lead"))
    set_status(agent["id"], "working", task)
    await bus.publish("agent.status", {"agent_id": agent["id"], "status": "working", "task": task})
    summary = "%s in %s, contact %s, source %s." % (
        lead.get("company", "unknown company"),
        lead.get("city", "unknown city"),
        lead.get("name", "unknown"),
        lead.get("source", "manual"),
    )
    await bus.publish("task.step", {"step": "research", "agent_id": agent["id"], "text": summary})
    return {"research": summary}


async def qualify_node(state: OutreachState) -> OutreachState:
    lead = state["lead"]
    score = int(lead.get("score", 70))
    await bus.publish("task.step", {"step": "qualify", "text": "Lead score %d" % score})
    return {"score": score}


async def draft_node(state: OutreachState) -> OutreachState:
    lead = state["lead"]
    draft = "Hi %s, %s I can send two options that fit %s. Shall I?" % (
        lead.get("name", "there"),
        state.get("research", ""),
        lead.get("interest", "your requirement"),
    )
    channel = lead.get("channel", "whatsapp")
    await bus.publish(
        "approval.requested",
        {"thread_id": state.get("thread_id", ""), "lead": lead, "draft": draft, "channel": channel},
    )
    return {"draft": draft, "channel": channel}


async def send_node(state: OutreachState) -> OutreachState:
    lead = state["lead"]
    text = "Sent to %s on %s" % (lead.get("name", "the lead"), state.get("channel", "whatsapp"))
    await bus.publish("task.step", {"step": "send", "text": text})
    await bus.publish("lead.sent", {"lead": lead, "channel": state.get("channel", "whatsapp")})
    for agent in list_agents():
        if agent["department"] == "outreach" and agent["status"] == "working":
            set_status(agent["id"], "idle", "Waiting for work")
            await bus.publish("agent.status", {"agent_id": agent["id"], "status": "idle", "task": "Waiting for work"})
    return {"outcome": "sent"}


def build_graph():
    try:
        from langgraph.checkpoint.memory import MemorySaver
        from langgraph.graph import END, StateGraph
    except ImportError as exc:
        raise RuntimeError(
            "app.graph needs the optional langgraph package; "
            "install it to build the outreach workflow") from exc
    graph = StateGraph(OutreachState)
    graph.add_node("research", research_node)
    graph.add_node("qualify", qualify_node)
    graph.add_node("draft", draft_node)
    graph.add_node("send", send_node)
    graph.set_entry_point("research")
    graph.add_edge("research", "qualify")
    graph.add_edge("qualify", "draft")
    graph.add_edge("draft", "send")
    graph.add_edge("send", END)
    return graph.compile(checkpointer=MemorySaver(), interrupt_before=["send"])


_workflow = None


def __getattr__(name: str):
    # PEP 562 lazy module attribute: `from app.graph import workflow`
    # builds (and caches) the graph on first access, not at import time.
    global _workflow
    if name == "workflow":
        if _workflow is None:
            _workflow = build_graph()
        return _workflow
    raise AttributeError("module %r has no attribute %r" % (__name__, name))
