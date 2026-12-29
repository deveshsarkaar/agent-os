"""Named-agent selection for LiveKit voice rooms (MUSE-VOICE-02).

The token endpoint resolves ``?agent=<id|name>`` inside the demo tenant
only, stamps the choice into the room metadata, and the worker reads it
back so that agent itself answers, in its own gender-pool voice.  No
agent in the metadata means the existing Nia broker behaviour.

Resolution rules: numeric id, exact full name, or first name, all
case-insensitive.  Unknown or ambiguous (two agents share the first
name) raises :class:`AgentResolutionError`; other tenants' agents are
never visible, so their ids/names resolve exactly like unknown ones.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Agent, Tenant
from .profiles import VOICE_OPTIONS, resolve_voice_profile

# Gemini prebuilt voice (app.voice.profiles) -> Google Cloud TTS voice
# name used by the LiveKit google plugin.  The Chirp3-HD family reuses
# the same voice names, so gender pools carry over unchanged.  Verify
# against the deployed plugin version; see docs/VOICE_PLAN.md.
LIVEKIT_TTS_VOICES: Dict[str, str] = {
    voice: "hi-IN-Chirp3-HD-%s" % voice
    for pool in VOICE_OPTIONS.values() for voice in pool
}


class AgentResolutionError(LookupError):
    """Unknown or ambiguous agent selector (maps to HTTP 404)."""


def demo_tenant_id(db: Session) -> Optional[int]:
    row = db.scalar(select(Tenant).where(
        Tenant.slug == settings.demo_tenant_slug))
    return row.id if row is not None else None


def resolve_agent(db: Session, tenant_id: int, selector: str) -> Agent:
    """Resolve id / full name / first name inside one tenant only."""
    text = (selector or "").strip()
    if not text:
        raise AgentResolutionError("agent selector is empty")
    agents: List[Agent] = list(db.scalars(select(Agent).where(
        Agent.tenant_id == tenant_id)).all())
    if text.isdigit():
        for agent in agents:
            if agent.id == int(text):
                return agent
        raise AgentResolutionError("agent not found: %s" % text)
    lowered = text.lower()
    exact = [a for a in agents if (a.name or "").strip().lower() == lowered]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise AgentResolutionError("ambiguous agent name: %s" % text)
    first = [a for a in agents
             if (a.name or "").strip().lower().split()[:1] == [lowered]]
    if len(first) == 1:
        return first[0]
    if len(first) > 1:
        raise AgentResolutionError(
            "ambiguous agent name: %s (use the agent id)" % text)
    raise AgentResolutionError("agent not found: %s" % text)


def agent_payload(agent: Agent) -> Dict[str, Any]:
    """Same identity fields as GET /api/agents/{id}/voice-profile."""
    gender, voice = resolve_voice_profile(agent.name, agent.gender,
                                          agent.voice)
    return {"id": agent.id, "name": agent.name,
            "role": agent.role or "", "department": agent.department,
            "gender": gender, "voice": voice}


def room_metadata(agent: Agent) -> str:
    """JSON stamped into the LiveKit room configuration metadata."""
    return json.dumps({"agent_id": agent.id, "agent_name": agent.name})


def parse_room_metadata(raw: Any) -> Optional[Dict[str, Any]]:
    """Defensive read: missing/malformed metadata means Nia default."""
    if not raw or not isinstance(raw, str):
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    agent_id = data.get("agent_id")
    agent_name = data.get("agent_name")
    if not isinstance(agent_id, int) or isinstance(agent_id, bool):
        return None
    if not isinstance(agent_name, str) or not agent_name.strip():
        return None
    choice: Dict[str, Any] = {"agent_id": agent_id,
                              "agent_name": agent_name.strip()}
    lead_id = data.get("lead_id")
    if isinstance(lead_id, int) and not isinstance(lead_id, bool):
        choice["lead_id"] = lead_id
    return choice


def livekit_tts_voice(gemini_voice: str) -> str:
    """Map a profile voice to the LiveKit Google TTS voice name."""
    return LIVEKIT_TTS_VOICES.get(
        (gemini_voice or "").strip(),
        LIVEKIT_TTS_VOICES["Kore"])


def build_instructions(profile: Dict[str, Any],
                       context: Optional[Dict[str, Any]] = None,
                       pack_key: str = "") -> str:
    """Instructions for a named agent, grounded in real context only.

    Counts come from the same helper as POST /api/agents/{id}/ask;
    when context is unavailable the counts are unknown (dash), and the
    agent must say so instead of inventing a number.
    """
    name = profile.get("name") or "the agent"
    role = profile.get("role") or "-"
    department = profile.get("department") or "-"
    lines = [
        "You are %s, %s in the %s department%s. You are speaking on a "
        "live voice call in warm Hindi-English (Hinglish). Speak short "
        "sentences, never more than two at a time. Answer as yourself, "
        "in first person; never claim to be Nia or another agent."
        % (name, role, department,
           (" (%s pack)" % pack_key) if pack_key else ""),
        "Never state or promise a price, a discount or any approval; "
        "refuse politely, say the human team will confirm, and "
        "escalate to a human. If the caller is upset or asks for a "
        "person, hand over immediately.",
    ]
    if context:
        today = context.get("today") or {}
        lines.append(
            "Real context (use only these facts, never invent numbers): "
            "status %s; current task %s; tools %s; today leads %s, "
            "runs %s, approvals %s. If a count is '-' it is unknown; "
            "say you do not have that number."
            % (context.get("status") or "-",
               context.get("current_task") or "-",
               ", ".join(context.get("tools") or []) or "-",
               today.get("leads", "-"), today.get("runs", "-"),
               today.get("approvals", "-")))
    else:
        lines.append(
            "Today's counts are unknown (-); if asked for numbers, say "
            "clearly that you do not have them right now instead of "
            "guessing.")
    lines.append(
        "You may book a site visit with book_site_visit when the caller "
        "agrees to a concrete slot, and hand_over when a human is "
        "needed.")
    return " ".join(lines)


def load_named_agent(agent_id: int) -> Optional[Dict[str, Any]]:
    """Worker-side lookup: profile + ask-context, demo tenant only.

    Returns None when the agent is not in the demo tenant or the API
    stack (DB/FastAPI) is unavailable in the worker environment.
    """
    try:
        from ..agents.routes import _context
        from ..db import SessionLocal, bind_tenant
    except Exception:
        return None
    db = SessionLocal()
    try:
        tenant_id = demo_tenant_id(db)
        if tenant_id is None:
            return None
        bind_tenant(db, tenant_id)
        agent = db.get(Agent, agent_id)
        if agent is None or agent.tenant_id != tenant_id:
            return None
        tenant = db.get(Tenant, tenant_id)
        return {"profile": agent_payload(agent),
                "context": _context(db, tenant_id, agent),
                "pack_key": (tenant.pack_key if tenant else "") or ""}
    except Exception:
        return None
    finally:
        db.close()
