"""Ask one agent by voice/text: Gemini answer plus Gemini TTS audio.

POST /api/agents/{agent_id}/ask {text, language, history?}
  -> {answer, audio_base64, audio_mime}
POST /api/agents/{agent_id}/ask/stream {text, language, history?}
  -> NDJSON audio/text/done/error events (Gemini Live, M-PROD-15;
     see app.agents.live_stream).  Same auth/tenant as /ask.

The answer is grounded in the agent's real role, department, tools and
today's tenant counts. The Gemini key comes only from the stored
environment (GEMINI_API_KEY); it never lives in code or chat. When the
key is missing or TTS fails, the text answer still returns with
audio_base64 null — never a 503 for that. Tenant scoped; in demo mode
the explicit demo tenant resolves read-only, like the meetings room.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import wave
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import bind_tenant, get_db
from ..leads import Lead
from ..models import Agent, Approval, AuditEvent, Tenant, User, WorkflowRun
from ..security import current_user, resolve_tenant
from ..tooling import tools_for_agent
from ..voice.profiles import VOICE_OPTIONS, public_profile, resolve_voice_profile
from .live_stream import sanitize_history, stream_live_answer

router = APIRouter(prefix="/api/agents", tags=["agents"])

TTS_MODEL = "gemini-3.8-flash-tts"
TTS_FALLBACK_MODELS: Tuple[str, ...] = ("gemini-2.5-flash-preview-tts",)
TTS_VOICE = "Kore"
ANSWER_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
ANSWER_FALLBACK_MODELS: Tuple[str, ...] = ("gemini-3.5-flash-lite",
                                           "gemini-3.7-flash",
                                           "gemini-flash-lite-latest")
_API = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"


def _model_chain(primary: str, fallbacks: Tuple[str, ...]) -> Tuple[str, ...]:
    ordered = []
    for name in (primary,) + fallbacks:
        if name and name not in ordered:
            ordered.append(name)
    return tuple(ordered)


def _gemini_post(api_key: str, models: Tuple[str, ...],
                 body: Dict[str, Any], timeout: int) -> Dict[str, Any]:
    """POST to Gemini, moving on when a model is retired, busy or rate limited."""
    import httpx

    headers = {"x-goog-api-key": api_key}
    last_error = "no model tried"
    for model in models:
        try:
            response = httpx.post(_API % model, headers=headers, json=body,
                                  timeout=timeout)
        except Exception as exc:  # network hiccup: try the next model
            last_error = "%s: %s" % (model, exc)
            continue
        if response.status_code in (404, 429, 500, 503):
            last_error = "%s -> HTTP %s" % (model, response.status_code)
            continue
        response.raise_for_status()
        return response.json()
    raise RuntimeError("Gemini unavailable: %s" % last_error)

class AskRequest(BaseModel):
    text: str
    language: str = ""
    # Optional [{role: user|assistant, text}] turns (max 12 used).
    # Typed loosely on purpose: malformed history is ignored by
    # sanitize_history, never a 422, and never persisted.
    history: Optional[Any] = None


class VoiceUpdate(BaseModel):
    gender: Optional[Literal["male", "female"]] = None
    voice: Optional[str] = None


def _tenant(authorization: str = Header(default=""),
            x_tenant_id: str = Header(default=""),
            db: Session = Depends(get_db)) -> int:
    if authorization.startswith("Bearer "):
        user: User = current_user(authorization, db)
        return resolve_tenant(user, db, x_tenant_id)
    if authorization:
        raise HTTPException(status_code=401, detail="invalid authorization")
    if not settings.demo_mode:
        raise HTTPException(status_code=401, detail="missing bearer token")
    row = db.scalar(select(Tenant).where(Tenant.slug == settings.demo_tenant_slug))
    if row is None:
        raise HTTPException(status_code=404, detail="demo tenant not found")
    return bind_tenant(db, row.id)


def _agent_profile(agent: Agent) -> Dict[str, Any]:
    return public_profile(agent.id, agent.name, agent.role or "",
                          agent.department, agent.gender, agent.voice)


def _today_count(db: Session, model: Any, tenant_id: int, start: datetime) -> int:
    return int(db.scalar(select(func.count()).select_from(model).where(
        model.tenant_id == tenant_id, model.created_at >= start)) or 0)


def _context(db: Session, tenant_id: int, agent: Agent) -> Dict[str, Any]:
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0,
                                               microsecond=0)
    return {
        "agent": agent.name,
        "role": agent.role or "specialist",
        "department": agent.department,
        "skills": [x.strip() for x in (agent.skills or "").split(",") if x.strip()],
        "status": agent.status,
        "current_task": agent.current_task,
        "tools": tools_for_agent(db, agent),
        "today": {
            "leads": _today_count(db, Lead, tenant_id, today),
            "runs": _today_count(db, WorkflowRun, tenant_id, today),
            "approvals": _today_count(db, Approval, tenant_id, today),
        },
    }


def _fallback_answer(ctx: Dict[str, Any], text: str) -> str:
    """Hindi spoken answer, used only when Gemini cannot be reached."""
    today = ctx["today"]
    task = ctx["current_task"] or "काम के लिए तैयार"
    parts = ["मैं %s हूँ, %s विभाग में %s हूँ। अभी मैं %s।"
             % (ctx["agent"], ctx["department"], ctx["role"], task)]
    if not today["leads"] and not today["runs"] and not today["approvals"]:
        parts.append("सच ये है कि आज का कोई डेटा नहीं है — आज शून्य लीड, "
                     "शून्य रन और शून्य अप्रूवल आए हैं।")
    else:
        parts.append("आज के असली आंकड़े: %d लीड, %d रन और %d अप्रूवल।"
                     % (today["leads"], today["runs"], today["approvals"]))
    if ctx["tools"]:
        parts.append("मेरे टूल्स: %s।" % ", ".join(ctx["tools"][:5]))
    return " ".join(parts)


def _instruction(ctx: Dict[str, Any], language: str) -> str:
    """Shared grounded spoken-answer instruction (/ask and Live)."""
    wanted = (language or "").strip().lower()
    if wanted.startswith("en"):
        language_line = "Answer in simple spoken English."
    else:
        # Default is Hindi in Devanagari: the speech engine reads this text
        # aloud and pronounces Devanagari Hindi naturally.
        language_line = ("Always answer in Hindi written in Devanagari script, "
                         "simple everyday Hindi. Keep names, numbers and tool "
                         "names as they are.")
    return (
        "You are %s, a %s in the %s department, answering your boss out loud "
        "on a call. %s Keep it short: two or three spoken sentences, plain "
        "text only, no lists, no markdown, no emoji. Use ONLY the facts in "
        "the JSON context; never invent numbers. If today's counts are all "
        "zero, say clearly that there is no data today."
        % (ctx["agent"], ctx["role"], ctx["department"], language_line))


def gemini_answer(api_key: str, ctx: Dict[str, Any], text: str,
                  language: str,
                  history: Optional[List[Dict[str, str]]] = None) -> str:
    """One short spoken answer from Gemini, grounded in ctx only."""
    contents = [{"role": "model" if turn["role"] == "assistant" else "user",
                 "parts": [{"text": turn["text"]}]}
                for turn in (history or [])]
    contents.append({"role": "user", "parts": [{"text": json.dumps(
        {"question": text, "context": ctx}, ensure_ascii=False)}]})
    body = {
        "systemInstruction": {"parts": [{"text": _instruction(ctx, language)}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.3, "maxOutputTokens": 400},
    }
    data = _gemini_post(api_key, _model_chain(ANSWER_MODEL,
                                               ANSWER_FALLBACK_MODELS),
                        body, 45)
    candidates = data.get("candidates") or []
    parts = ((candidates[0] if candidates else {}).get("content") or {}).get("parts") or []
    answer = "".join(p.get("text", "") for p in parts
                     if not p.get("thought")).strip()
    if not answer:
        raise ValueError("empty Gemini answer")
    return answer


def _pcm_to_wav(pcm: bytes, rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm)
    return buf.getvalue()


def _speech_text(text: str) -> str:
    """Clean an answer for speaking: no markdown/emoji, no repeated lines, short."""
    clean = re.sub(r"[*_`#]+", "", text or "")
    clean = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF]", "", clean)
    clean = re.sub(r"\s+", " ", clean).strip()
    sentences = [s.strip() for s in re.split(r"(?<=[।.!?])\s+", clean)
                 if s.strip()]
    unique: list = []
    for sentence in sentences:
        if not unique or sentence != unique[-1]:
            unique.append(sentence)
    kept: list = []
    size = 0
    for sentence in unique:
        if kept and size + len(sentence) > 600:
            break
        kept.append(sentence)
        size += len(sentence) + 1
    return " ".join(kept)


def gemini_tts(api_key: str, text: str,
               voice: str = TTS_VOICE) -> Tuple[str, str]:
    """Gemini TTS clip as (base64, mime) in the agent's own voice."""
    speech = _speech_text(text)
    if not speech:
        raise ValueError("nothing to speak")
    body = {
        "contents": [{"parts": [{"text": speech}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {
                "voiceName": voice or TTS_VOICE}}},
        },
    }
    data = _gemini_post(api_key, _model_chain(TTS_MODEL, TTS_FALLBACK_MODELS),
                        body, 60)
    candidates = data.get("candidates") or []
    parts = ((candidates[0] if candidates else {}).get("content") or {}).get("parts") or []
    for part in parts:
        inline = part.get("inlineData") or part.get("inline_data") or {}
        raw_b64 = inline.get("data")
        if not raw_b64:
            continue
        mime = inline.get("mimeType") or inline.get("mime_type") or ""
        if "wav" in mime or "mpeg" in mime or "mp3" in mime:
            return raw_b64, ("audio/mpeg" if ("mpeg" in mime or "mp3" in mime)
                             else "audio/wav")
        # Gemini TTS returns raw PCM16; wrap it as a playable WAV.
        rate = 24000
        for token in mime.replace(";", " ").split():
            if token.startswith("rate="):
                try:
                    rate = int(token.split("=", 1)[1])
                except ValueError:
                    pass
        wav = _pcm_to_wav(base64.b64decode(raw_b64), rate)
        return base64.b64encode(wav).decode(), "audio/wav"
    raise ValueError("no audio in TTS response")


@router.post("/{agent_id}/ask")
def ask(agent_id: int, req: AskRequest, tenant_id: int = Depends(_tenant),
        db: Session = Depends(get_db)) -> Dict[str, Any]:
    agent = db.get(Agent, agent_id)
    if agent is None or agent.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="agent not found")
    text = (req.text or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="text is required")
    ctx = _context(db, tenant_id, agent)
    profile = _agent_profile(agent)
    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GEMINI") or "").strip()
    answer: Optional[str] = None
    if api_key:
        try:
            answer = gemini_answer(api_key, ctx, text, req.language,
                                   sanitize_history(req.history))
        except Exception:
            answer = None
    if not answer:
        answer = _fallback_answer(ctx, text)
    audio_base64: Optional[str] = None
    audio_mime: Optional[str] = None
    if api_key:
        try:
            audio_base64, audio_mime = gemini_tts(
                api_key, answer, profile["voice"])
        except Exception:
            audio_base64, audio_mime = None, None
    return {"answer": answer, "audio_base64": audio_base64,
            "audio_mime": audio_mime}


@router.post("/{agent_id}/ask/stream")
async def ask_stream(agent_id: int, req: AskRequest, request: Request,
                     tenant_id: int = Depends(_tenant),
                     db: Session = Depends(get_db)) -> StreamingResponse:
    """Gemini Live NDJSON stream; same auth/tenant/404/422 as /ask.

    Unavailable Live (no key/package/model) is a clean NDJSON error
    event with a /ask fallback hint, never a 5xx crash.
    """
    agent = db.get(Agent, agent_id)
    if agent is None or agent.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="agent not found")
    text = (req.text or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="text is required")
    ctx = _context(db, tenant_id, agent)
    profile = _agent_profile(agent)
    events = stream_live_answer(
        agent_id=agent_id, api_key=(os.getenv("GEMINI_API_KEY") or os.getenv("GEMINI")
                 or "").strip() or None,
        instruction=_instruction(ctx, req.language),
        voice=profile["voice"], text=text, context=ctx,
        history=sanitize_history(req.history), request=request)
    return StreamingResponse(events, media_type="application/x-ndjson",
                             headers={"X-Accel-Buffering": "no",
                                      "Cache-Control": "no-cache"})


@router.get("/{agent_id}/voice-profile")
def voice_profile(agent_id: int, tenant_id: int = Depends(_tenant),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    agent = db.get(Agent, agent_id)
    if agent is None or agent.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="agent not found")
    return _agent_profile(agent)


@router.patch("/{agent_id}/voice")
def update_voice(agent_id: int, req: VoiceUpdate,
                 tenant_id: int = Depends(_tenant),
                 db: Session = Depends(get_db)) -> Dict[str, Any]:
    agent = db.get(Agent, agent_id)
    if agent is None or agent.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="agent not found")
    if req.gender is None and req.voice is None:
        raise HTTPException(status_code=422, detail="gender or voice is required")
    current_gender, current_voice = resolve_voice_profile(
        agent.name, agent.gender, agent.voice)
    new_gender = req.gender or current_gender
    if req.voice is not None:
        if req.voice not in VOICE_OPTIONS[new_gender]:
            raise HTTPException(
                status_code=422,
                detail="voice must be one of: %s"
                       % ", ".join(VOICE_OPTIONS[new_gender]))
        new_voice = req.voice
    elif new_gender != current_gender:
        new_gender, new_voice = resolve_voice_profile(
            agent.name, new_gender, "")
    else:
        new_voice = current_voice
    agent.gender = new_gender
    agent.voice = new_voice
    db.add(AuditEvent(tenant_id=tenant_id, actor="dashboard",
                      action="agent.voice_updated", target=agent.name,
                      meta=json.dumps({"gender": new_gender, "voice": new_voice})))
    db.commit()
    return _agent_profile(agent)
