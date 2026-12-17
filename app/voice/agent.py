"""LiveKit agent worker: answers a call and books a site visit.

Run beside the API:  python -m app.voice.agent dev
It speaks Hinglish and submits agreed site visits and handover requests to the backend.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request

from livekit import agents
from livekit.agents import Agent, AgentSession, RunContext, StopResponse, function_tool, llm
from livekit.plugins import deepgram, google, silero

API_BASE = os.environ.get("VOICE_API_BASE", "http://127.0.0.1:8000")
BROKER_NAME = os.environ.get("VOICE_BROKER_NAME", "Ghar Leads")

RESTRICTED_REPLY = "Maaf kijiye, price, discount ya approval ke liye team se baat karni hogi."
# Catch common direct requests before they reach the LLM. The instructions also cover
# indirect requests and other phrasings that a transcript keyword check might miss.
RESTRICTED_TERMS = re.compile(
    r"\b(?:pric(?:e[sd]?|ing)|costs?|rates?|discounts?|rebates?|approv(?:al[s]?|e[ds]?|ing)|"
    r"daam|dam|keemat|kimat|kitne\s+(?:ka|ki|mein)|chhoot)\b"
    r"|कीमत|दाम|छूट|मंज़ूरी|मंजूरी|प्राइस|डिस्काउंट|अप्रूवल",
    re.IGNORECASE,
)


def post(path: str, body: dict) -> dict:
    data = json.dumps(body).encode()
    req = urllib.request.Request(API_BASE + path, data=data,
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as res:
        return json.loads(res.read() or b"{}")


class Broker(Agent):
    def __init__(self) -> None:
        super().__init__(instructions=(
            f"You are Nia, a warm Hindi-English (Hinglish) assistant for {BROKER_NAME}, a real "
            "estate office in Noida. Speak short sentences, never more than two at a time. "
            "Ask for the budget, the area and the timeline before suggesting anything. If the "
            "caller wants a visit, ask for their preferred time and book only once they agree. "
            "Do not invent slots or claim a booking or handover succeeded unless the tool says so. "
            "Refuse all requests for a price, discount or approval, including estimates, ranges, "
            "percentages, negotiations, and confirming or repeating a figure or decision the "
            "caller provides. You may ask for their budget but never turn it into a quote. "
            f"For restricted requests, say: {RESTRICTED_REPLY} "
            "If the caller is upset or asks for a person, request a human handover immediately."
        ))

    async def on_user_turn_completed(self, turn_ctx: llm.ChatContext,
                                     new_message: llm.ChatMessage) -> None:
        if RESTRICTED_TERMS.search(new_message.text_content or ""):
            self.session.say(RESTRICTED_REPLY, add_to_chat_ctx=False)
            raise StopResponse()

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
        if not project.strip() or not when.strip():
            return "Visit not recorded. Ask for a project and preferred time."
        try:
            result = post("/api/voice/visit", {"project": project, "when": when,
                                               "name": name, "phone": phone})
        except (OSError, ValueError):
            return "I couldn't verify that the visit was recorded."
        if not isinstance(result, dict) or not result.get("id"):
            return "I couldn't verify that the visit was recorded."
        return "The visit request was recorded. Its time is not confirmed."

    @function_tool
    async def hand_over(self, context: RunContext, reason: str) -> str:
        """Hand the call to a human when the caller asks, or the case is risky.

        Args:
            reason: why a human is needed.
        """
        try:
            post("/api/voice/handover", {"reason": reason})
        except (OSError, ValueError):
            return "I couldn't verify that a handover request was recorded."
        return "A human handover was requested."


async def entrypoint(ctx: agents.JobContext) -> None:
    await ctx.connect()
    session = AgentSession(
        stt=deepgram.STT(model="nova-3", language="multi"),
        llm=google.LLM(model=os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")),
        tts=google.TTS(language="hi-IN"),
        vad=silero.VAD.load(),
        preemptive_generation=False,
    )
    await session.start(room=ctx.room, agent=Broker())
    await session.generate_reply(instructions="Greet the caller in Hinglish and ask what they are looking for.")


if __name__ == "__main__":
    agents.cli.run_app(agents.WorkerOptions(entrypoint_fnc=entrypoint))
