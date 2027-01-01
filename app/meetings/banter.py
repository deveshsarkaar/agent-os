"""Ambient Hinglish meeting banter for the live meeting screen.

The roster always comes from the tenant's real agents. Gemini is optional: when
it is unavailable or returns something unusable we return a deterministic,
office-safe script built only from names, departments and roles. No numbers or
performance claims are invented.
"""
from __future__ import annotations

import json
import os
import random
import re
from typing import Any, Dict, List

_MOODS = {"proud", "teasing", "sassy", "peacemaker", "calm", "savage",
          "defensive", "amused", "neutral"}


def _public_agent(agent: Any) -> Dict[str, Any]:
    return {"agent_id": agent.id, "name": agent.name,
            "department": agent.department or "",
            "role": agent.role or "specialist"}


def _make_turn(agent: Dict[str, Any], text: str, mood: str,
               interrupt: bool) -> Dict[str, Any]:
    return {"agent_id": agent["agent_id"], "name": agent["name"],
            "department": agent["department"], "role": agent["role"],
            "text": text, "mood": mood, "interrupt": bool(interrupt)}


def fallback_banter(agents: List[Dict[str, Any]],
                    seed: str = "") -> List[Dict[str, Any]]:
    """Eight varied Indian-office turns from the tenant's own roster.

    Lines come from the large Hinglish dialogue bank (see banter_bank.py) and
    are filled with real roster names and departments, so every seed gives a
    different round and the same seed stays deterministic for tests.
    """
    from . import banter_bank

    items = banter_bank.compose(agents, seed)
    return [_make_turn(item["speaker"], item["text"], item["mood"],
                       item["interrupt"]) for item in items]


def _gemini_generate(api_key: str, roster: List[Dict[str, Any]],
                     seed: str) -> List[Dict[str, Any]]:
    """Ask Gemini for a typed JSON banter array; raises if malformed."""
    from ..agents import routes as agent_routes

    system = (
        "You are the writer for an Indian office team's short live meeting "
        "banter. Write original Hinglish lines (Hindi in Latin script, "
        "natural young Indian office tone). Create 6 to 10 very short turns "
        "of 8 to 18 words each using at least 4 distinct agents from the JSON "
        "roster. Rhythm: a short status, a friendly leg-pull, a comeback, "
        "someone interrupts mid-sentence, a colleague plays peacemaker, then "
        "the next status. Keep it office-safe and warm. Use ONLY the supplied "
        "agent_id, name, department and role. NEVER invent numbers, counts, "
        "sales figures or performance claims. Do not copy names or mascots "
        "from other products. Mark 1 or 2 comebacks with interrupt true. "
        "Return ONLY a JSON array of objects with keys: agent_id, text, mood "
        "(proud, teasing, sassy, peacemaker, calm, savage or neutral), "
        "interrupt (boolean)."
    )
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(
            {"roster": roster, "seed": seed or "daily"},
            ensure_ascii=False)}]}],
        "generationConfig": {"temperature": 0.85, "maxOutputTokens": 900,
                              "responseMimeType": "application/json"},
    }
    data = agent_routes._gemini_post(
        api_key,
        agent_routes._model_chain(agent_routes.ANSWER_MODEL,
                                  agent_routes.ANSWER_FALLBACK_MODELS),
        body, 20)
    candidates = data.get("candidates") or []
    first = (candidates[0] if candidates else {}).get("content") or {}
    parts = first.get("parts") or []
    raw = "".join(p.get("text", "") for p in parts
                  if not p.get("thought")).strip()
    raw = re.sub(r"^\x60\x60\x60(?:json)?|\x60\x60\x60$", "", raw,
                 flags=re.I).strip()
    parsed = json.loads(raw)
    if isinstance(parsed, dict):
        parsed = parsed.get("turns") or parsed.get("banter") or []
    if not isinstance(parsed, list):
        raise ValueError("banter response is not a list")
    return parsed


def normalise_turns(items: List[Dict[str, Any]],
                    roster: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by_id = {agent["agent_id"]: agent for agent in roster}
    by_name = {agent["name"].strip().lower(): agent for agent in roster}
    cleaned: List[Dict[str, Any]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        agent = None
        try:
            agent = by_id.get(int(item.get("agent_id")))
        except (TypeError, ValueError):
            agent = None
        if agent is None:
            agent = by_name.get(str(item.get("name", "")).strip().lower())
        text = " ".join(str(item.get("text", "") or "").split())
        if agent is None or not text:
            continue
        if len(text) > 220:
            text = text[:217].rstrip() + "..."
        if any(ch.isdigit() for ch in text):
            continue
        mood = str(item.get("mood", "neutral") or "neutral").strip().lower()
        if mood not in _MOODS:
            mood = "neutral"
        cleaned.append(_make_turn(agent, text, mood,
                                  bool(item.get("interrupt", False))))
    if len(cleaned) < 6 or len({t["agent_id"] for t in cleaned}) < 4:
        return []
    return cleaned[:10]


def generate_banter(db: Any, tenant_id: int, seed: str = "") -> Dict[str, Any]:
    from sqlalchemy import select
    from ..models import Agent

    agents = db.scalars(select(Agent).where(Agent.tenant_id == tenant_id)
                        .order_by(Agent.id)).all()
    roster = [_public_agent(agent) for agent in agents]
    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GEMINI") or "").strip()
    source = "fallback"
    turns: List[Dict[str, Any]] = []
    if api_key and len(roster) >= 4:
        try:
            turns = normalise_turns(
                _gemini_generate(api_key, roster[:20], seed), roster)
            if turns:
                source = "gemini"
        except Exception:
            turns = []
    if not turns:
        turns = fallback_banter(roster, seed)
    from . import banter_bank

    variety = banter_bank.bank_stats(len(roster))
    boss_lines = banter_bank.pick_boss_lines(
        random.Random("pv-boss|%s" % (seed or "")), 20)
    return {"tenant_id": tenant_id, "source": source,
            "roster_size": len(roster), "turns": turns,
            "variety": variety, "boss_lines": boss_lines}
