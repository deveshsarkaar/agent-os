"""FastAPI service: bootstrap, live events, runs, agents and approvals."""
import asyncio
import json
import uuid
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .events import bus
from .graph import workflow
from .registry import CONNECTORS, DEPARTMENTS, TEMPLATES, add_agent, list_agents

app = FastAPI(title="Agent OS")

PENDING: Dict[str, Dict[str, Any]] = {}


class RunRequest(BaseModel):
    lead: Dict[str, Any]
    thread_id: Optional[str] = None


class AgentRequest(BaseModel):
    name: str
    department: str
    role: str
    connector: str


@app.get("/api/bootstrap")
def bootstrap() -> Dict[str, Any]:
    return {
        "departments": DEPARTMENTS,
        "agents": list_agents(),
        "connectors": CONNECTORS,
        "templates": TEMPLATES,
        "pending": list(PENDING.values()),
    }


@app.get("/api/agents")
def get_agents() -> List[Dict[str, Any]]:
    return list_agents()


@app.post("/api/agents")
async def create_agent(req: AgentRequest) -> Dict[str, Any]:
    if req.department not in [d["id"] for d in DEPARTMENTS]:
        raise HTTPException(status_code=400, detail="unknown department")
    agent = add_agent(req.name, req.department, req.role, req.connector)
    await bus.publish("agent.added", agent)
    return agent


@app.get("/api/events")
async def events() -> StreamingResponse:
    queue = bus.subscribe()

    async def stream():
        try:
            for event in bus.history[-50:]:
                yield "data: %s\n\n" % json.dumps(event)
            while True:
                event = await queue.get()
                yield "data: %s\n\n" % json.dumps(event)
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/run")
async def run_outreach(req: RunRequest) -> Dict[str, Any]:
    thread_id = req.thread_id or uuid.uuid4().hex
    config = {"configurable": {"thread_id": thread_id}}
    state = {"tenant_id": "demo", "thread_id": thread_id, "lead": req.lead}

    async def runner() -> None:
        async for _ in workflow.astream(state, config):
            pass
        snapshot = workflow.get_state(config)
        if snapshot.next:
            PENDING[thread_id] = {"thread_id": thread_id, "leads": [req.lead], "next": list(snapshot.next)}

    asyncio.create_task(runner())
    return {"thread_id": thread_id}


@app.post("/api/approvals/{thread_id}")
async def decide(thread_id: str, decision: str = "approve") -> Dict[str, Any]:
    config = {"configurable": {"thread_id": thread_id}}
    if decision not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="decision must be approve or reject")
    PENDING.pop(thread_id, None)
    if decision == "reject":
        await bus.publish("approval.rejected", {"thread_id": thread_id})
        return {"ok": True, "decision": "rejected"}

    async def resume() -> None:
        async for _ in workflow.astream(None, config):
            pass

    asyncio.create_task(resume())
    return {"ok": True, "decision": "approved"}


app.mount("/", StaticFiles(directory="web", html=True), name="web")
