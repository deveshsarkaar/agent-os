"""Named-agent selection for LiveKit voice rooms (MUSE-VOICE-02).

The token endpoint resolves ``?agent=<id|name>`` inside the demo tenant
only, stamps the choice into the room metadata, and the worker reads it
back so that agent itself answers, in its own gender-pool voice.  No
agent in the metadata means the existing Nia broker behaviour.

Resolution rules: numeric id, exact full name, or first name, all
case-insensitive.  After those, a conservative pronunciation-tolerant
fallback (M-PROD-14) accepts slight STT mishearings of common Indian
names -- vowel length (Puja/Pooja, Dipak/Deepak), aspiration
(Silpa/Shilpa), b/v and j/z swaps (Kabya/Kavya), devoicing
(Mohid/Mohit) and one-edit errors (Leha/Neha) -- only when one agent
is clearly the best match.  Unknown or ambiguous (two agents share
the first name, or two are equally close) raises
:class:`AgentResolutionError`; other tenants' agents are never
visible, so their ids/names resolve exactly like unknown ones.  A
fuzzy hit reports ``corrected_from`` so the agent can say the correct
name back out loud (correction UX).
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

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


def _phonetic_key(name: str) -> str:
    """Collapse common Indian-English STT spelling variations.

    Vowel length (aa/ee/oo), aspiration (kh/gh/ch/jh/th/dh/ph/bh/sh),
    b/v/w, j/z, s/sh, devoicing (d/t, b/p, g/k) and glide-y (Riya/Ria)
    all fold to one key, so a mishearing and the real name compare
    equal.  Deliberately lossy: only used with a clear-best check.
    """
    text = re.sub(r"[^a-z]", "", (name or "").lower())
    for src, dst in (("sh", "s"), ("chh", "c"), ("ch", "c"), ("kh", "k"),
                     ("gh", "g"), ("jh", "j"), ("th", "t"), ("dh", "d"),
                     ("ph", "f"), ("bh", "b"), ("aa", "a"), ("ee", "i"),
                     ("oo", "u"), ("ai", "e"), ("au", "o")):
        text = text.replace(src, dst)
    text = text.replace("v", "b").replace("w", "b").replace("z", "j")
    text = text.replace("f", "p")  # ph/f/p fold together
    text = re.sub(r"(?<=[aeiou])y(?=[aeiou])", "", text)  # Riya -> ria
    text = re.sub(r"(.)\1+", r"\1", text)  # doubled letters
    return text


def _edit_distance(a: str, b: str) -> int:
    """Levenshtein distance, capped early above 2 (only <=1 matters)."""
    if abs(len(a) - len(b)) > 2:
        return 3
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _fuzzy_match(agents: List[Agent], text: str) -> Optional[Agent]:
    """Clear-best pronunciation match on first names, else None.

    Score 0 = same phonetic key, 1 = one edit on the phonetic key or
    the raw spelling.  Anything worse, or a tie for best, is rejected
    so the caller still answers 404 instead of guessing a person.
    """
    heard = text.strip().lower()
    if len(heard) < 3:
        return None
    heard_key = _phonetic_key(heard)
    scored: List[Tuple[int, Agent]] = []
    for agent in agents:
        first = (agent.name or "").strip().lower().split()[:1]
        if not first:
            continue
        name = first[0]
        key = _phonetic_key(name)
        if key == heard_key:
            score = 0
        elif (_edit_distance(key, heard_key) <= 1
              or _edit_distance(name, heard) <= 1):
            score = 1
        else:
            continue
        scored.append((score, agent))
    if not scored:
        return None
    scored.sort(key=lambda item: item[0])
    best_score, best = scored[0]
    tied = [a for score, a in scored if score == best_score]
    if len({a.id for a in tied}) > 1:
        return None  # ambiguous: never guess between two people
    return best


def resolve_agent_detailed(db: Session, tenant_id: int,
                           selector: str) -> Tuple[Agent, Optional[str]]:
    """Resolve id / name; also return the misheard form when corrected.

    ``corrected_from`` is the caller's selector when the fuzzy
    fallback (not an exact match) found the agent, else None.
    """
    text = (selector or "").strip()
    if not text:
        raise AgentResolutionError("agent selector is empty")
    agents: List[Agent] = list(db.scalars(select(Agent).where(
        Agent.tenant_id == tenant_id)).all())
    if text.isdigit():
        for agent in agents:
            if agent.id == int(text):
                return agent, None
        raise AgentResolutionError("agent not found: %s" % text)
    lowered = text.lower()
    exact = [a for a in agents if (a.name or "").strip().lower() == lowered]
    if len(exact) == 1:
        return exact[0], None
    if len(exact) > 1:
        raise AgentResolutionError("ambiguous agent name: %s" % text)
    first = [a for a in agents
             if (a.name or "").strip().lower().split()[:1] == [lowered]]
    if len(first) == 1:
        return first[0], None
    if len(first) > 1:
        raise AgentResolutionError(
            "ambiguous agent name: %s (use the agent id)" % text)
    fuzzy = _fuzzy_match(agents, text)
    if fuzzy is not None:
        return fuzzy, text
    raise AgentResolutionError("agent not found: %s" % text)


def resolve_agent(db: Session, tenant_id: int, selector: str) -> Agent:
    """Resolve id / full name / first name inside one tenant only."""
    return resolve_agent_detailed(db, tenant_id, selector)[0]


def agent_payload(agent: Agent) -> Dict[str, Any]:
    """Same identity fields as GET /api/agents/{id}/voice-profile."""
    gender, voice = resolve_voice_profile(agent.name, agent.gender,
                                          agent.voice)
    return {"id": agent.id, "name": agent.name,
            "role": agent.role or "", "department": agent.department,
            "gender": gender, "voice": voice}


def room_metadata(agent: Agent,
                  corrected_from: Optional[str] = None) -> str:
    """JSON stamped into the LiveKit room configuration metadata."""
    data: Dict[str, Any] = {"agent_id": agent.id, "agent_name": agent.name}
    if corrected_from:
        data["corrected_from"] = corrected_from
    return json.dumps(data)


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
    corrected = data.get("corrected_from")
    if isinstance(corrected, str) and corrected.strip():
        choice["corrected_from"] = corrected.strip()
    return choice


def livekit_tts_voice(gemini_voice: str) -> str:
    """Map a profile voice to the LiveKit Google TTS voice name."""
    return LIVEKIT_TTS_VOICES.get(
        (gemini_voice or "").strip(),
        LIVEKIT_TTS_VOICES["Kore"])


def build_instructions(profile: Dict[str, Any],
                       context: Optional[Dict[str, Any]] = None,
                       pack_key: str = "",
                       corrected_from: Optional[str] = None) -> str:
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
    if corrected_from:
        lines.append(
            "The caller asked for '%s', which was heard slightly wrong: "
            "in your first greeting, politely say your correct name out "
            "loud to confirm, e.g. 'Main %s hoon' -- never make the "
            "caller feel corrected." % (corrected_from, name))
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
