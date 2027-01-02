"""Meeting director and speaker engine for the AI office room.

Implements the behavioural contract in Propvance-Meeting-Prompt.txt: one
decision per event, silence first, floor control in code, grounded speech from
the runtime state only, and a strict JSON object back to the caller. Gemini
generates the selected speaker's words when configured; a deterministic
rule-based path keeps the endpoint useful and testable without a key.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

_HERE = Path(__file__).resolve().parent
with open(_HERE / "meeting_training.json", "r", encoding="utf-8") as _fh:
    _TRAINING = json.load(_fh)

COMBINED_SYSTEM_PROMPT: str = _TRAINING["combined_system_prompt"]
SHARED_RULES: str = _TRAINING.get("shared_rules", "")
DIRECTOR_PROMPT: str = _TRAINING.get("director_prompt", "")
SPEAKER_PROMPT: str = _TRAINING.get("speaker_prompt", "")
DEFAULT_ROSTER: Dict[str, Dict[str, Any]] = _TRAINING.get("roster", {})
TURN_SCHEMA: Dict[str, Any] = _TRAINING.get("turn_schema", {})

VALID_INTENTS = {"answer", "clarify", "handoff", "correct", "discuss",
                 "recap", "greet", "silence"}
VALID_TONES = {"neutral", "warm", "focused", "concerned", "light"}
SILENCE = {"speaker": None, "intent": "silence", "tone": "neutral", "text": ""}

_STOP_EVENTS = {"host_partial", "speech_partial", "human_partial", "host_hold",
                "hold", "pause", "host_stop", "host_interrupt", "barge_in",
                "interrupt", "host_end", "meeting_end", "end", "close",
                "host_leave"}
_PEER_EVENTS = {"peer_final", "peer_turn", "agent_final", "agent_turn",
                "speaker_final", "discussion_turn"}
_PARTIAL_EVENTS = ("partial", "interim", "barge", "interrupt", "stop",
                   "hold", "pause", "end", "close", "leave")

_STOP_COMMANDS = ("ruko", "ruk jao", "rukо", "chup", "chupp", "shant", "shaant",
                  "quiet", "silence", "stop", "mat bolo", "mat boliye",
                  "bas karo", "band karo", "sirf suno", "bas suno", "suno",
                  "pehle meri suno", "meri suno", "hold on", "wait karo",
                  "do minute", "ek minute ruko", "listen only", "just listen",
                  "रुको", "रुक जाओ", "चुप", "शांत", "बस करो", "मत बोलो",
                  "सिर्फ सुनो", "बस सुनो", "पहले मेरी सुनो", "मेरी सुनो")
_FILLERS = {"hmm", "hm", "hmmm", "hmm hmm", "haan", "han", "ha", "acha",
            "achha", "accha", "ok", "okay", "theek", "theek hai", "ji",
            "haan ji", "हम्म", "हाँ", "हां", "अच्छा", "ठीक", "जी"}
_GREETINGS = ("hello", "hi", "hey", "namaste", "namaskar", "good morning",
              "good evening", "salaam", "हैलो", "नमस्ते", "नमस्कार")
_DISCUSS_WORDS = ("discuss", "discussion", "baat karo", "baat kijiye",
                  "aapas mein baat", "aapas me baat", "milkar decide",
                  "चर्चा", "बहस", "मिलकर तय", "मिलकर तय करो", "बात करो")
_AUDIO_WORDS = ("aawaz", "awaaz", "awaz", "sunai", "sunayi", "sun rahi",
                "sun raha", "आवाज़", "आवाज", "सुनाई", "सुन रही", "सुन रहा")
_AI_WORDS = ("insan ho", "human ho", "asli ho", "ai ho", "robot ho", "bot ho",
             "इंसान हो", "असली हो", "एआई हो", "रोबोट हो", "आर्टिफिशियल")
_URGENT_WORDS = ("complaint", "shikayat", "शिकायत", "problem", "dikkat",
                 "issue", "fail", "failed", "fail ho", "error", "urgent",
                 "jaldi", "turant", "तुरंत", "गलत", "wrong", "missing")

_LANE_WORDS = {
    "retries": ("retry", "retries", "stalled", "stuck", "atka", "atke",
                "atki", "fail", "failed", "failure", "error", "exception",
                "missed", "miss", "chhoot", "chhut", "handover", "attempt",
                "connection", "drop", "dropped", "nahi utha", "not connected",
                "recover", "रिट्राई", "अटक", "फेल", "गड़बड़", "हैंडओवर",
                "दोबारा कोशिश", "कनेक्ट"),
    "qualifier": ("qualif", "qualified", "requirement", "budget", "fit",
                  "intent", "interested", "decision maker", "timeline",
                  "purchase", "hot lead", "lead quality", "need", "requirement",
                  "बजट", "जरूरत", "ज़रूरत", "योग्य", "दिलचस्पी", "खरीद"),
    "followup": ("callback", "call back", "follow up", "followup", "reply",
                 "replied", "jawab", "customer bola", "scheduled", "promise",
                 "promised", "next step", "whatsapp", "message", "reminder",
                 "visit", "slot", "कॉलबैक", "जवाब", "फॉलो", "मैसेज",
                 "विजिट", "स्लॉट", "अगला कदम"),
    "crm": ("crm", "data", "record", "duplicate", "entries", "count",
            "kitne", "kitna", "kitni", "total", "number", "report", "summary",
            "recap", "sync", "overlap", "dashboard", "stats", "farak",
            "difference", "why different", "source", "history", "reconcil",
            "audit", "कितने", "कितनी", "कितना", "रिपोर्ट", "डेटा", "रिकॉर्ड",
            "गिनती", "फ़र्क", "फर्क", "डुप्लिकेट", "दोहरा", "कुल", "नंबर"),
}
_SECOND_PERSON = ("tum", "tumne", "tumhara", "tumse", "tumhe", "aap",
                  "aapne", "aapka", "aapse", "aapko", "bolo", "boliye", "bol",
                  "batao", "bataiye", "bata", "answer", "jawab", "suno",
                  "tum hi", "sirf tum", "तुम", "तुमने", "तुम्हें", "आप",
                  "आपने", "बोलो", "बोलिए", "बताओ", "बताइए", "जवाब", "सुनो")
_NEGATIONS = ("nahi", "nahin", "mat", "not", "chhodo", "rehne do", "skip",
              "नहीं", "मत", "छोड़ो", "छोड़ो", "मना")
_POSSESSIVE = ("ki", "ka", "ke", "ne", "se", "ko", "का", "की", "के", "ने", "से", "को")


def _norm(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


def _plain(value: Any) -> str:
    out = []
    for ch in _norm(value):
        if ch.isalnum() or ch == "_" or ch.isspace() or unicodedata.category(ch).startswith("M"):
            out.append(ch)
        else:
            out.append(" ")
    return " ".join("".join(out).split())


def _hits(text: str, words) -> int:
    return sum(1 for word in words if word and word in text)


def _word_hit(text: str, word: str) -> bool:
    if not word:
        return False
    if any(ord(ch) > 127 for ch in word) or " " in word:
        return word in text
    return re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", text) is not None


def _contains_any(text: str, words) -> bool:
    return any(_word_hit(text, word) for word in words)


def _resolve_id(raw: Any, roster: Dict[str, Dict[str, Any]]) -> Optional[str]:
    if raw is None:
        return None
    key = str(raw).strip()
    if key in roster:
        return key
    plain = _plain(key)
    for rid, info in roster.items():
        if plain and plain == _plain(rid):
            return rid
        name = _plain(info.get("name"))
        if not name:
            continue
        if plain == name:
            return rid
        first = name.split()[0]
        if len(first) >= 3 and plain == first:
            return rid
    return None


def build_roster(agents: Any = None, supplied: Any = None) -> Dict[str, Dict[str, Any]]:
    roster: Dict[str, Dict[str, Any]] = {}
    for rid, info in DEFAULT_ROSTER.items():
        entry = dict(info)
        entry["id"] = rid
        roster[rid] = entry
    items: List[Dict[str, Any]] = []
    if isinstance(supplied, dict):
        for key, val in supplied.items():
            if isinstance(val, dict):
                item = dict(val)
                item.setdefault("id", str(key))
                items.append(item)
    elif isinstance(supplied, list):
        for val in supplied:
            if isinstance(val, dict) and val.get("id") is not None:
                items.append(dict(val))
    for item in items:
        rid = str(item.get("id")).strip()
        if not rid:
            continue
        entry = dict(roster.get(rid, {}))
        entry.update(item)
        entry["id"] = rid
        entry["name"] = str(entry.get("name") or rid)
        entry["role"] = str(entry.get("role") or entry.get("department") or "specialist")
        roster[rid] = entry
    for agent in agents or []:
        if isinstance(agent, dict):
            aid = agent.get("id")
            name = agent.get("name") or ""
            role = agent.get("role") or agent.get("department") or "specialist"
            department = agent.get("department") or ""
            skills = agent.get("skills") or ""
            muted = bool(agent.get("muted"))
        else:
            aid = getattr(agent, "id", None)
            name = getattr(agent, "name", "") or ""
            role = getattr(agent, "role", None) or getattr(agent, "department", None) or "specialist"
            department = getattr(agent, "department", "") or ""
            skills = getattr(agent, "skills", "") or ""
            muted = False
        if aid is None:
            continue
        rid = str(aid)
        roster[rid] = {"id": rid, "name": str(name or rid), "role": str(role),
                       "department": str(department),
                       "owns": ("%s %s" % (role, skills)).strip(),
                       "style": "", "example": "", "muted": muted}
    return roster


def _eligible(state: Dict[str, Any], roster: Dict[str, Dict[str, Any]]) -> List[str]:
    raw = state.get("eligible_speakers")
    ids: List[str] = []
    if raw is None:
        ids = [rid for rid, info in roster.items() if not info.get("muted")]
    else:
        if isinstance(raw, str):
            raw = [raw]
        if isinstance(raw, (list, tuple, set)):
            for item in raw:
                rid = _resolve_id(item, roster)
                if rid and rid not in ids:
                    ids.append(rid)
    muted_ids = set()
    for item in state.get("muted") or []:
        rid = _resolve_id(item, roster)
        muted_ids.add(rid if rid else _plain(item))
    result = []
    for rid in ids:
        info = roster.get(rid) or {}
        if info.get("muted"):
            continue
        if rid in muted_ids or _plain(info.get("name")) in muted_ids:
            continue
        result.append(rid)
    return result


def _lane(info: Dict[str, Any]) -> str:
    rid = _norm(info.get("id"))
    if rid == "isha":
        return "followup"
    if rid == "amit":
        return "qualifier"
    if rid == "rohan":
        return "retries"
    if rid == "anjali":
        return "crm"
    blob = _plain(" ".join(str(info.get(k) or "") for k in
                           ("role", "owns", "department", "name")))
    if any(k in blob for k in ("crm", "data steward", "data analyst",
                               "analyst", "record", "report", "data")):
        return "crm"
    if any(k in blob for k in ("qualif", "sales", "requirement", "intake")):
        return "qualifier"
    if any(k in blob for k in ("retry", "recover", "exception", "stalled",
                               "collection", "escalation")):
        return "retries"
    if any(k in blob for k in ("follow", "outreach", "customer", "reply",
                               "support", "calling", "callback")):
        return "followup"
    return "other"


def _mentions(text: str, roster: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    lowered = str(text or "").casefold()
    found: List[Dict[str, Any]] = []
    for rid, info in roster.items():
        aliases = set()
        name = str(info.get("name") or "").strip().casefold()
        if name:
            aliases.add(name)
            first = name.split()[0]
            if len(first) >= 3:
                aliases.add(first)
        if rid and len(rid) >= 3 and rid.isalpha():
            aliases.add(rid.casefold())
        for alias in aliases:
            if not alias:
                continue
            pat = r"(?<![\w])" + re.escape(alias) + r"(?![\w])"
            for match in re.finditer(pat, lowered, flags=re.UNICODE):
                found.append({"id": rid, "start": match.start(),
                              "end": match.end(), "alias": alias})
    found.sort(key=lambda m: (m["start"], -(m["end"] - m["start"])))
    deduped: List[Dict[str, Any]] = []
    for mention in found:
        if deduped and mention["start"] < deduped[-1]["end"]:
            if mention["id"] != deduped[-1]["id"]:
                continue
            deduped[-1] = mention
            continue
        deduped.append(mention)
    return deduped


def _resolve_addressee(text: str, roster: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    mentions = _mentions(text, roster)
    candidates: List[str] = []
    excluded: set = set()
    lowered = str(text or "").casefold()
    for idx, mention in enumerate(mentions):
        after_end = mentions[idx + 1]["start"] if idx + 1 < len(mentions) else len(lowered)
        raw_seg = lowered[mention["end"]:after_end]
        seg = _plain(raw_seg)
        head = seg.split()[:4]
        if _contains_any(seg[:80], _NEGATIONS) and _hits(seg[:80], _NEGATIONS) > 0:
            after_plain = _plain(raw_seg[:40])
            if _hits(after_plain, _NEGATIONS) > 0:
                excluded.add(mention["id"])
                continue
        direct = False
        rest = lowered[mention["end"]:]
        stripped = rest.lstrip()
        if stripped[:1] in (",", ":", "-", "!"):
            direct = True
        if head and (head[0] == "ji" or head[0] in ("bolo", "boliye", "batao", "bataiye")):
            direct = True
        if "sirf" in _plain(lowered[max(0, mention["start"] - 12):mention["start"]]) or "only" in lowered[max(0, mention["start"] - 12):mention["start"]]:
            direct = True
        if _contains_any(seg[:100], _SECOND_PERSON):
            direct = True
        if direct and mention["id"] not in excluded:
            candidates.append(mention["id"])
    return {"candidates": candidates, "excluded": excluded}


def _is_stop_command(text: str) -> bool:
    plain = _plain(text)
    if not plain:
        return False
    words = plain.split()
    if _contains_any(plain, _STOP_COMMANDS):
        if len(words) <= 8:
            return True
        first = " ".join(words[:4])
        if _contains_any(first, _STOP_COMMANDS):
            return True
    return False


def _is_greeting_only(text: str) -> bool:
    plain = _plain(text)
    words = plain.split()
    if not words or len(words) > 7:
        return False
    if not _contains_any(plain, _GREETINGS):
        return False
    question_words = ("kya", "kaise", "kitne", "kitna", "kab", "kaun", "kyu",
                      "kyun", "batao", "bataiye", "?", "क्या", "कैसे", "कितने",
                      "कब", "कौन", "क्यों", "बताओ")
    return not any(q in plain or q in str(text or "").lower() for q in question_words)


def _source_facts(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = state.get("authorised_facts") or []
    facts = [dict(f) for f in raw if isinstance(f, dict)]
    topic = _plain(state.get("topic"))
    if topic and len(facts) > 1:
        scoped = [f for f in facts if not f.get("scope") or _plain(f.get("scope")) == topic]
        if scoped:
            return scoped
    return facts


def _short_time(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.strftime("%d %b, %H:%M")
    except ValueError:
        return raw[:32]


def _human_key(key: str) -> str:
    mapping = {"checked_owner": "owner verified", "awaiting_check": "check baaki",
               "owner_tag": "owner tag"}
    return mapping.get(key, key.replace("_", " "))


def _format_fact(fact: Dict[str, Any], prefix: str = "") -> str:
    source = str(fact.get("source") or "verified data").strip()
    when = _short_time(fact.get("as_of"))
    pairs = []
    for key, value in fact.items():
        if key in ("source", "as_of", "scope") or str(key).startswith("_"):
            continue
        if value is None or isinstance(value, (dict, list, tuple)):
            continue
        text_value = str(value).strip()
        if not text_value:
            continue
        pairs.append("%s %s" % (_human_key(str(key)), text_value))
    if not pairs:
        return ""
    head = "%s%s ke hisaab se" % (prefix, source)
    if when:
        head += " (%s)" % when
    return head + ": " + ", ".join(pairs) + "."


def _grounded_text(state: Dict[str, Any]) -> str:
    parts: List[str] = []
    for fact in _source_facts(state):
        line = _format_fact(fact)
        if line:
            parts.append(line)
    result = state.get("last_tool_result")
    if isinstance(result, dict) and result:
        flat = {k: v for k, v in result.items()
                if not isinstance(v, (dict, list, tuple)) and v is not None}
        if flat:
            line = _format_fact(flat, "tool result: ")
            if line:
                parts.append(line)
    if not parts:
        commitments = state.get("commitments") or []
        if commitments and isinstance(commitments, list):
            short = [str(c) for c in commitments if isinstance(c, (str, int, float))]
            if short:
                return "Abhi naya verified data nahi hai. Pehle tay baat: %s." % "; ".join(short)
        return ("Iska verified data mere paas nahi hai, isliye main koi number "
                "ya claim nahi bana raha. Pehle source check karna padega.")
    return " ".join(parts[:3])


def _fallback_text(state: Dict[str, Any], info: Dict[str, Any], intent: str) -> str:
    text = str(state.get("last_human_text") or "")
    plain = _plain(text)
    if intent == "greet":
        return "Namaste. Haan, saaf aa raha hai. Bataiye."
    if _contains_any(plain, _AI_WORDS):
        role = info.get("role") or "AI teammate"
        return "Main ek AI teammate hoon. Mera kaam: %s." % role
    if _contains_any(plain, _AUDIO_WORDS):
        return "Haan, saaf aa rahi hai."
    if intent == "clarify":
        target_id = state.get("target_agent_id")
        roster_name = str(state.get("_missing_name") or target_id or "wo")
        return ("%s abhi muted ya available nahi hain, isliye jawab nahi de sakte. "
                "Mute hata kar dobara poochhiye." % roster_name)
    return _grounded_text(state)


def _tone_for(state: Dict[str, Any], intent: str, text: str) -> str:
    plain = _plain(text)
    if intent == "greet":
        return "light"
    if _contains_any(plain, _URGENT_WORDS):
        return "concerned"
    if _hits(plain, _LANE_WORDS["crm"]) > 0 or any(ch.isdigit() for ch in text):
        return "focused"
    if intent in ("recap", "clarify"):
        return "focused"
    return "neutral"


def _pick_speaker(state: Dict[str, Any], roster: Dict[str, Dict[str, Any]],
                  eligible: List[str], facilitator: str) -> str:
    by_lane: Dict[str, Optional[str]] = {}
    for rid in eligible:
        lane = _lane(roster.get(rid) or {})
        by_lane.setdefault(lane, rid)
    text = _plain(state.get("last_human_text"))
    scores = {lane: _hits(text, words) for lane, words in _LANE_WORDS.items()}
    best_lane = max(scores, key=lambda lane: scores[lane]) if scores else ""
    if best_lane and scores.get(best_lane, 0) > 0 and by_lane.get(best_lane):
        return by_lane[best_lane]
    words = text.split()
    follow = any(w in text for w in ("aur kal", "aur uske", "usme", "phir usme",
                                     "what about", "and what", "और कल", "उसमें"))
    previous = _resolve_id(state.get("last_speaker") or state.get("previous_speaker")
                            or state.get("last_agent_id"), roster)
    if follow and len(words) <= 6 and previous in eligible:
        return previous
    return facilitator


def _gemini_generate(api_key: str, state: Dict[str, Any], plan: Dict[str, Any],
                     roster: Dict[str, Dict[str, Any]], eligible: List[str]) -> Dict[str, Any]:
    from ..agents import routes as agent_routes

    runtime = dict(state)
    runtime["roster"] = [roster[rid] for rid in eligible]
    runtime["controller_floor"] = {"speaker": plan["speaker"],
                                   "intent": plan["intent"], "tone": plan["tone"]}
    system = COMBINED_SYSTEM_PROMPT + (
        "\n\nFINAL OUTPUT: Return exactly one JSON object with keys speaker, "
        "intent, tone, text and nothing else. Use an eligible roster ID from "
        "runtime roster as speaker, or null for silence. Never send metadata "
        "to the voice. The deterministic controller has already enforced the "
        "floor in controller_floor; stay within it."
    )
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(
            {"runtime_event": runtime}, ensure_ascii=False)}]}],
        "generationConfig": {"temperature": 0.35, "maxOutputTokens": 500,
                              "responseMimeType": "application/json"},
    }
    data = agent_routes._gemini_post(
        api_key,
        agent_routes._model_chain(agent_routes.ANSWER_MODEL,
                                  agent_routes.ANSWER_FALLBACK_MODELS),
        body, 25)
    candidates = data.get("candidates") or []
    first = (candidates[0] if candidates else {}).get("content") or {}
    parts = first.get("parts") or []
    raw = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
    raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.I).strip()
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("director response is not an object")
    return parsed


def _allowed_digits(state: Dict[str, Any]) -> set:
    blob = json.dumps({"facts": state.get("authorised_facts"),
                       "tool": state.get("last_tool_result"),
                       "commitments": state.get("commitments"),
                       "human": state.get("last_human_text"),
                       "history": state.get("heard_history"),
                       "as_of": state.get("as_of")}, ensure_ascii=False)
    return set(re.findall(r"\d+(?:\.\d+)?", blob))


def _validate_llm(parsed: Dict[str, Any], plan: Dict[str, Any], state: Dict[str, Any],
                  roster: Dict[str, Dict[str, Any]], eligible: List[str]) -> Optional[Dict[str, Any]]:
    if not isinstance(parsed, dict):
        return None
    intent = _norm(parsed.get("intent") or "answer")
    tone = _norm(parsed.get("tone") or "neutral")
    raw_speaker = parsed.get("speaker")
    text = " ".join(str(parsed.get("text") or "").split())
    if intent == "silence" or raw_speaker is None:
        if intent == "silence" or not text:
            if plan["speaker"] is not None:
                return None
            return dict(SILENCE)
        return None
    if intent not in VALID_INTENTS or tone not in VALID_TONES:
        return None
    speaker = _resolve_id(raw_speaker, roster)
    if speaker not in eligible:
        return None
    if plan.get("_locked") and speaker != plan["speaker"]:
        return None
    if not text:
        return None
    if len(text) > 700:
        text = text[:697].rstrip() + "..."
    allowed = _allowed_digits(state)
    for number in re.findall(r"\d+(?:\.\d+)?", text):
        if number not in allowed:
            return None
    return {"speaker": speaker, "intent": intent, "tone": tone, "text": text}


def plan_turn(state: Dict[str, Any], agents: Any = None) -> Dict[str, Any]:
    state = state or {}
    roster = build_roster(agents, state.get("roster"))
    eligible = _eligible(state, roster)
    event = _norm(state.get("event") or "")
    meeting_state = _norm(state.get("meeting_state") or "active")
    text = str(state.get("last_human_text") or "").strip()

    def silent() -> Dict[str, Any]:
        return dict(SILENCE)

    if not eligible:
        return silent()
    if meeting_state in ("ended", "over", "closed", "hold", "on hold", "on_hold", "paused"):
        return silent()
    if state.get("human_speaking") is True:
        return silent()
    if state.get("transcript_final") is False:
        return silent()
    if state.get("listening_only") is True:
        return silent()
    if event in _STOP_EVENTS or any(word in event for word in _PARTIAL_EVENTS):
        return silent()
    if event in _PEER_EVENTS:
        try:
            budget = int(state.get("peer_turns_remaining") or 0)
        except (TypeError, ValueError):
            budget = 0
        if budget <= 0:
            return silent()
    try:
        req_budget = int(state.get("requested_discussion_remaining") or 0)
    except (TypeError, ValueError):
        req_budget = 0
    if "discussion" in event and req_budget <= 0:
        return silent()
    if text and _is_stop_command(text):
        return silent()
    if text and _plain(text) in _FILLERS:
        return silent()
    if not text and event not in ("host_join", "human_join", "greet", "greeting"):
        return silent()

    fac = _resolve_id(state.get("facilitator"), roster)
    if fac not in eligible:
        lane_fac = next((rid for rid in eligible
                         if _lane(roster.get(rid) or {}) == "crm"), None)
        fac = lane_fac or eligible[0]

    greeting = _is_greeting_only(text)
    intent = "greet" if greeting else "answer"
    if not greeting and _contains_any(_plain(text), _DISCUSS_WORDS):
        if req_budget > 0:
            intent = "discuss"
    if not greeting and any(w in _plain(text) for w in ("recap", "summary", "nichod", "saaransh",
                                                         "रिकैप", "सारांश", "सार")):
        intent = "recap"
    if event in ("host_join", "human_join", "greet", "greeting") and not text:
        intent = "greet"

    address = _resolve_addressee(text, roster) if text else {"candidates": [], "excluded": set()}
    explicit_raw = state.get("target_agent_id") or state.get("target_speaker")
    explicit = _resolve_id(explicit_raw, roster)
    target: Optional[str] = None
    if address["candidates"]:
        target = address["candidates"][-1]
    elif explicit and explicit not in address["excluded"]:
        target = explicit

    if target is not None:
        if target not in eligible or target in address["excluded"]:
            missing_name = (roster.get(target) or {}).get("name") or target
            patched = dict(state)
            patched["_missing_name"] = missing_name
            hint = _fallback_text(patched, roster.get(fac) or {}, "clarify")
            return {"speaker": fac, "intent": "clarify", "tone": "neutral",
                    "text": hint, "_locked": True}
        return {"speaker": target, "intent": intent,
                "tone": _tone_for(state, intent, text), "_locked": True}

    if address["excluded"] and not address["candidates"]:
        raw_ex = next(iter(address["excluded"]), "")
        name = (roster.get(raw_ex) or {}).get("name") or raw_ex
        return {"speaker": fac, "intent": "clarify", "tone": "neutral",
                "text": "Theek hai, %s se nahi. Aap kis se jawab chahte hain?" % name,
                "_locked": True}

    if greeting or intent == "greet":
        return {"speaker": fac, "intent": "greet", "tone": "light",
                "text": _fallback_text(state, roster.get(fac) or {}, "greet"),
                "_locked": False}
    speaker = _pick_speaker(state, roster, eligible, fac)
    if speaker not in eligible:
        speaker = fac
    return {"speaker": speaker, "intent": intent,
            "tone": _tone_for(state, intent, text), "_locked": False}


def run_turn(state: Dict[str, Any], agents: Any = None) -> Dict[str, Any]:
    roster = build_roster(agents, (state or {}).get("roster"))
    eligible = _eligible(state or {}, roster)
    plan = plan_turn(state, agents)
    if plan["intent"] == "silence":
        return dict(SILENCE)
    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GEMINI") or "").strip()
    if api_key:
        try:
            parsed = _gemini_generate(api_key, state or {}, plan, roster, eligible)
            checked = _validate_llm(parsed, plan, state or {}, roster, eligible)
            if checked is not None:
                return checked
        except Exception:
            pass
    info = roster.get(plan["speaker"]) or {}
    text = plan.get("text")
    if not text:
        text = _fallback_text(state or {}, info, plan["intent"])
    return {"speaker": plan["speaker"], "intent": plan["intent"],
            "tone": plan["tone"], "text": text}


def public_turn(turn: Dict[str, Any]) -> Dict[str, Any]:
    return {"speaker": turn.get("speaker"), "intent": turn.get("intent") or "silence",
            "tone": turn.get("tone") or "neutral", "text": turn.get("text") or ""}
