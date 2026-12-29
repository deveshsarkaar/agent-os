"""LiveKit agent worker: answers a call and books a site visit.

Run beside the API:  python -m app.voice.agent dev
It joins every room the token endpoint creates, speaks Hinglish, and records the
outcome through the same backend the dashboard reads, so nothing is invented.

Named agents (MUSE-VOICE-02): when the room metadata carries
``{agent_id, agent_name}`` (stamped by GET /api/voice/token?agent=...),
that agent itself answers, with instructions from its real role,
department, pack and ask-context, in its own gender-pool voice.  No
metadata (or malformed metadata) keeps the existing Nia broker.
"""
from __future__ import annotations

import json
import os
import urllib.request
import uuid
from typing import Any, Dict, Optional, Tuple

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
    """Default Nia broker; also the base for a named agent.

    ``agent_id``/``lead_id`` are posted with every tool record (null
    when unknown) so the dashboard knows who spoke and for which
    lead.  Each Broker serves one call, so it caches a stable
    idempotency key per booking/handover: a repeated tool call in
    the same call returns the same record instead of a duplicate.
    """

    def __init__(self, instructions: Optional[str] = None,
                 agent_id: Optional[int] = None,
                 lead_id: Optional[int] = None,
                 corrected_from: Optional[str] = None) -> None:
        super().__init__(instructions=instructions
                         or AGENT_PROMPT.format(broker=BROKER_NAME))
        self.agent_id = agent_id
        self.lead_id = lead_id
        self.corrected_from = corrected_from
        self._visit_keys: Dict[str, str] = {}
        self._handover_key: Optional[str] = None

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
        fingerprint = "|".join(
            part.strip().lower() for part in (project, when, name, phone))
        key = self._visit_keys.setdefault(
            fingerprint, "call:%s" % uuid.uuid4().hex)
        result = post("/api/voice/visit", {"project": project, "when": when,
                                           "name": name, "phone": phone,
                                           "agent_id": self.agent_id,
                                           "lead_id": self.lead_id,
                                           "idempotency_key": key})
        return "Visit noted as %s. The team will confirm on WhatsApp." % result.get("id", "new")

    @function_tool
    async def hand_over(self, context: RunContext, reason: str) -> str:
        """Hand the call to a human when the caller asks, or the case is risky.

        Args:
            reason: why a human is needed.
        """
        if self._handover_key is None:
            self._handover_key = "call:%s" % uuid.uuid4().hex
        post("/api/voice/handover", {"reason": reason,
                                     "agent_id": self.agent_id,
                                     "lead_id": self.lead_id,
                                     "idempotency_key": self._handover_key})
        return "A team member will call back shortly."


def select_speaker(metadata_raw: Any) -> Tuple[Broker, Optional[str]]:
    """Pick who speaks from room metadata; returns (agent, tts_voice).

    No/malformed metadata -> Nia broker, default TTS voice (None).
    Named metadata -> that agent; if the DB lookup fails the agent
    still answers under its metadata name with unknown role/counts
    (dash), never silently as Nia or another agent.
    """
    from .named import (build_instructions, livekit_tts_voice,
                        load_named_agent, parse_room_metadata)
    from .profiles import resolve_voice_profile

    choice = parse_room_metadata(metadata_raw)
    if choice is None:
        return Broker(lead_id=_metadata_lead_id(metadata_raw)), None
    loaded = load_named_agent(choice["agent_id"])
    if loaded is not None:
        profile = loaded["profile"]
        instructions = build_instructions(
            profile, loaded["context"], loaded["pack_key"],
            corrected_from=choice.get("corrected_from"))
    else:
        gender, voice = resolve_voice_profile(choice["agent_name"])
        profile = {"id": choice["agent_id"], "name": choice["agent_name"],
                   "role": "", "department": "",
                   "gender": gender, "voice": voice}
        instructions = build_instructions(
            profile, None, "", corrected_from=choice.get("corrected_from"))
    speaker = Broker(instructions=instructions, agent_id=profile["id"],
                     lead_id=choice.get("lead_id"),
                     corrected_from=choice.get("corrected_from"))
    return speaker, livekit_tts_voice(profile["voice"])


def _metadata_lead_id(metadata_raw: Any) -> Optional[int]:
    """lead_id from room metadata even in Nia mode; else None."""
    if not isinstance(metadata_raw, str) or not metadata_raw:
        return None
    try:
        data = json.loads(metadata_raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    lead_id = data.get("lead_id")
    if isinstance(lead_id, int) and not isinstance(lead_id, bool):
        return lead_id
    return None


def _room_metadata(ctx: Any) -> Any:
    room = getattr(ctx, "room", None)
    metadata = getattr(room, "metadata", None)
    if metadata:
        return metadata
    job = getattr(ctx, "job", None)
    return getattr(job, "metadata", None)


async def entrypoint(ctx: agents.JobContext) -> None:
    await ctx.connect()
    speaker, tts_voice = select_speaker(_room_metadata(ctx))
    tts_kwargs: Dict[str, Any] = {"language": "hi-IN"}
    if tts_voice:
        tts_kwargs["voice_name"] = tts_voice
    session = AgentSession(
        stt=deepgram.STT(model="nova-3", language="multi"),
        llm=google.LLM(model=os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")),
        tts=google.TTS(**tts_kwargs),
        vad=silero.VAD.load(),
    )
    await session.start(room=ctx.room, agent=speaker)
    if speaker.agent_id is None:
        greeting = "Greet the caller in Hinglish and ask what they are looking for."
    elif getattr(speaker, "corrected_from", None):
        greeting = ("Greet the caller in Hinglish as yourself. They "
                    "asked for '%s', heard slightly wrong, so politely "
                    "confirm your correct name out loud first (e.g. "
                    "'Main <your name> hoon'), then ask how you can help."
                    % speaker.corrected_from)
    else:
        greeting = ("Greet the caller in Hinglish as yourself, say your "
                    "name, and ask how you can help.")
    await session.generate_reply(instructions=greeting)


if __name__ == "__main__":
    agents.cli.run_app(agents.WorkerOptions(entrypoint_fnc=entrypoint))
