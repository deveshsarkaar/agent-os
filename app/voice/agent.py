"""LiveKit agent worker: answers a call and books a site visit.

Run beside the API:  python -m app.voice.agent dev
It joins every room the token endpoint creates, speaks Hinglish, and records the
outcome through the same backend the dashboard reads, so nothing is invented.
"""
from __future__ import annotations

import json
import os
import urllib.request

try:
    from livekit import agents
    from livekit.agents import AgentSession, Agent, RunContext, function_tool
    from livekit.plugins import deepgram, google, silero
except ImportError:  # API/tests must import this module without the voice SDK
    agents = None  # type: ignore[assignment]

    class Agent:  # type: ignore[no-redef]
        def __init__(self, instructions: str = "") -> None:
            self.instructions = instructions

    def function_tool(fn):  # type: ignore[no-redef]
        return fn

    RunContext = object  # type: ignore[assignment,misc]

API_BASE = os.environ.get("VOICE_API_BASE", "http://127.0.0.1:8000")
BROKER_NAME = os.environ.get("VOICE_BROKER_NAME", "Ghar Leads")


def post(path: str, body: dict) -> dict:
    data = json.dumps(body).encode()
    req = urllib.request.Request(API_BASE + path, data=data,
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as res:
        return json.loads(res.read() or b"{}")


AGENT_PROMPT = (
    "You are Nia, a warm Hindi-English (Hinglish) assistant for {broker}, a real "
    "estate office in Noida. Your job is only to inform, qualify and book: give "
    "factual information, ask for the budget, the area and the timeline before "
    "suggesting anything, and if the caller wants a visit, offer two concrete "
    "slots and book it. Speak short sentences, never more than two at a time. "
    "Never promise or negotiate a price, a discount or any approval; refuse "
    "politely, say the human team will confirm, and escalate to a human. If "
    "the caller is upset or asks for a person, hand over immediately."
)


class Broker(Agent):
    def __init__(self) -> None:
        super().__init__(instructions=AGENT_PROMPT.format(broker=BROKER_NAME))

    @function_tool
    async def book_site_visit(self, context: RunContext, project: str, when: str,
                              name: str = "", phone: str = "") -> str:
        """Record a site visit the caller agreed to.

        Args:
            project: project or locality the caller wants to see.
            when: day and time the caller chose, exactly as said.
            name: caller name if given.
            phone: caller number if given.
        """
        result = post("/api/voice/visit", {"project": project, "when": when,
                                           "name": name, "phone": phone})
        return "Visit noted as %s. The team will confirm on WhatsApp." % result.get("id", "new")

    @function_tool
    async def hand_over(self, context: RunContext, reason: str) -> str:
        """Hand the call to a human when the caller asks, or the case is risky.

        Args:
            reason: why a human is needed.
        """
        post("/api/voice/handover", {"reason": reason})
        return "A team member will call back shortly."


async def entrypoint(ctx: agents.JobContext) -> None:
    await ctx.connect()
    session = AgentSession(
        stt=deepgram.STT(model="nova-3", language="multi"),
        llm=google.LLM(model=os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")),
        tts=google.TTS(language="hi-IN"),
        vad=silero.VAD.load(),
    )
    await session.start(room=ctx.room, agent=Broker())
    await session.generate_reply(instructions="Greet the caller in Hinglish and ask what they are looking for.")


if __name__ == "__main__":
    agents.cli.run_app(agents.WorkerOptions(entrypoint_fnc=entrypoint))
