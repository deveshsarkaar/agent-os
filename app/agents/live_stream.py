"""Gemini Live streaming answer for one agent (M-PROD-15).

POST /api/agents/{id}/ask/stream speaks through a Gemini Live session
(model env GEMINI_LIVE_MODEL, default gemini-live-1) and streams
NDJSON events as they arrive: audio chunks (base64 PCM16, 24 kHz),
output-transcript deltas, then one done event with the full
transcript.  The google-genai package is imported lazily and the API
key stays server-side (never logged, never in an event): a missing
package/key/model or any Live failure becomes one clean NDJSON error
event so the frontend can fall back to POST /ask -- never a 5xx.
"""
from __future__ import annotations

import base64
import json
import logging
import os
from typing import Any, AsyncIterator, Dict, List, Optional

logger = logging.getLogger("agentos.live_stream")

LIVE_MODEL = os.getenv("GEMINI_LIVE_MODEL", "gemini-live-1")
AUDIO_RATE = 24000
MAX_HISTORY_TURNS = 12
MAX_HISTORY_CHARS = 1000


def sanitize_history(raw: Any) -> List[Dict[str, str]]:
    """Optional [{role: user|assistant, text}] history, defensively.

    Malformed entries are ignored (never a 422 for history), roles are
    allowlisted, each text is capped, and only the last 12 turns ride
    along.  Nothing is persisted.
    """
    if not isinstance(raw, list):
        return []
    turns: List[Dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "").strip().lower()
        text = item.get("text")
        if role not in ("user", "assistant") or not isinstance(text, str):
            continue
        text = text.strip()[:MAX_HISTORY_CHARS]
        if text:
            turns.append({"role": role, "text": text})
    return turns[-MAX_HISTORY_TURNS:]


def _event(payload: Dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False) + "\n"


def _error_event(message: str, agent_id: int) -> str:
    return _event({"type": "error", "message": message,
                   "fallback": "/api/agents/%d/ask" % agent_id})


def _connect(api_key: str, model: str, instruction: str, voice: str):
    """Open a Gemini Live session (lazy import; tests monkeypatch this).

    Returns the async context manager from client.aio.live.connect.
    Thinking config is omitted (minimal) for low time-to-first-audio.
    """
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    config = types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        system_instruction=instruction,
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=voice))),
        output_audio_transcription=types.AudioTranscriptionConfig(),
    )
    return client.aio.live.connect(model=model, config=config)


async def _send_turn(session: Any, role: str, text: str,
                     turn_complete: bool) -> None:
    """One client-content turn; plain dicts keep fakes/SDK both happy."""
    await session.send_client_content(
        turns=[{"role": role, "parts": [{"text": text}]}],
        turn_complete=turn_complete)


def _response_parts(response: Any):
    """Yield (kind, value) audio/text/complete from one Live response."""
    server = getattr(response, "server_content", None)
    if server is None and isinstance(response, dict):
        server = response.get("server_content") or response.get("serverContent")
    if server is None:
        return
    get = (lambda obj, key: obj.get(key)) if isinstance(server, dict) \
        else (lambda obj, key: getattr(obj, key, None))
    model_turn = get(server, "model_turn") or get(server, "modelTurn")
    parts = []
    if model_turn is not None:
        parts = model_turn.get("parts") if isinstance(model_turn, dict) \
            else getattr(model_turn, "parts", None)
    for part in parts or []:
        inline = part.get("inline_data") or part.get("inlineData") \
            if isinstance(part, dict) else getattr(part, "inline_data", None)
        if inline is None:
            continue
        data = inline.get("data") if isinstance(inline, dict) \
            else getattr(inline, "data", None)
        if data:
            yield "audio", data
    transcription = get(server, "output_transcription") \
        or get(server, "outputTranscription")
    if transcription is not None:
        text = transcription.get("text") if isinstance(transcription, dict) \
            else getattr(transcription, "text", None)
        if text:
            yield "text", text
    if get(server, "turn_complete") or get(server, "turnComplete"):
        yield "complete", None


async def stream_live_answer(*, agent_id: int, api_key: Optional[str],
                             instruction: str, voice: str, text: str,
                             context: Dict[str, Any],
                             history: List[Dict[str, str]],
                             request: Any = None,
                             model: Optional[str] = None
                             ) -> AsyncIterator[str]:
    """NDJSON event lines for one streamed spoken answer."""
    model = model or os.getenv("GEMINI_LIVE_MODEL", LIVE_MODEL)
    if not api_key:
        yield _error_event("Gemini Live is not configured", agent_id)
        return
    transcript: List[str] = []
    try:
        session_cm = _connect(api_key, model, instruction, voice)
    except Exception as exc:  # package missing / bad config: no 5xx
        logger.warning("gemini live unavailable: %s", type(exc).__name__)
        yield _error_event("Gemini Live is unavailable", agent_id)
        return
    try:
        async with session_cm as session:
            # Replay prior turns into the same session (no response
            # requested), then ask the new question with real context.
            for turn in history:
                await _send_turn(
                    session,
                    "model" if turn["role"] == "assistant" else "user",
                    turn["text"], turn_complete=False)
            await _send_turn(session, "user", json.dumps(
                {"question": text, "context": context},
                ensure_ascii=False), turn_complete=True)
            async for response in session.receive():
                if request is not None and await request.is_disconnected():
                    logger.info("gemini live client disconnected")
                    return
                done = False
                for kind, value in _response_parts(response):
                    if kind == "audio":
                        raw = value if isinstance(value, (bytes, bytearray)) \
                            else base64.b64decode(value)
                        yield _event({
                            "type": "audio",
                            "audio_base64": base64.b64encode(
                                bytes(raw)).decode(),
                            "mime": "audio/pcm;rate=%d" % AUDIO_RATE,
                            "rate": AUDIO_RATE})
                    elif kind == "text":
                        transcript.append(value)
                        yield _event({"type": "text", "text": value})
                    elif kind == "complete":
                        done = True
                if done:
                    break
    except Exception as exc:  # Live failure mid-stream: clean error
        logger.warning("gemini live stream failed: %s", type(exc).__name__)
        yield _error_event("Gemini Live stream failed", agent_id)
        return
    full = "".join(transcript).strip()
    # Empty transcript/audio is reported honestly as an empty answer.
    yield _event({"type": "done", "answer": full, "transcript": full,
                  "model": model})
