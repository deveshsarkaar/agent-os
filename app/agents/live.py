"""Gemini Live API streaming bridge for spoken agent replies.

Imported lazily by app.agents.routes so the rest of the application keeps
working if the optional google-genai client is unavailable. Audio is the
24 kHz 16-bit mono PCM stream produced by the Live API.
"""
from __future__ import annotations

import base64
from typing import Any, AsyncIterator, Dict, Optional, Sequence

RECEIVE_MIME = "audio/pcm;rate=24000"


async def _stream_model(api_key: str, model: str, system_prompt: str,
                        turns: Sequence[Dict[str, Any]], voice: str
                        ) -> AsyncIterator[Dict[str, Any]]:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key,
                          http_options={"api_version": "v1beta"})
    config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        output_audio_transcription=types.AudioTranscriptionConfig(),
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=voice or "Kore")
            )
        ),
        system_instruction=types.Content(
            parts=[types.Part(text=system_prompt)]),
    )
    async with client.aio.live.connect(model=model, config=config) as session:
        await session.send_client_content(turns=list(turns),
                                          turn_complete=True)
        async for response in session.receive():
            server_content = getattr(response, "server_content", None)
            if not server_content:
                continue
            if getattr(server_content, "interrupted", False):
                yield {"type": "interrupted"}
            model_turn = getattr(server_content, "model_turn", None)
            if model_turn:
                for part in (getattr(model_turn, "parts", None) or []):
                    inline = getattr(part, "inline_data", None)
                    data = (getattr(inline, "data", None)
                            if inline is not None else None)
                    if not data:
                        continue
                    if isinstance(data, str):
                        encoded = data
                    else:
                        encoded = base64.b64encode(data).decode("ascii")
                    yield {"type": "audio", "audio_base64": encoded,
                           "audio_mime": RECEIVE_MIME,
                           "mime": RECEIVE_MIME, "format": "pcm16"}
            transcript = getattr(server_content, "output_transcription", None)
            if transcript is not None:
                text = getattr(transcript, "text", None)
                if text:
                    yield {"type": "text", "text": text}
            if getattr(server_content, "turn_complete", False):
                yield {"type": "turn_complete"}
                break


async def stream_with_fallback(api_key: str, *, system_prompt: str,
                               turns: Sequence[Dict[str, Any]], voice: str,
                               models: Sequence[str]
                               ) -> AsyncIterator[Dict[str, Any]]:
    """Try Live models in order until one starts producing a response."""
    last_error: Optional[Exception] = None
    for model in models:
        emitted = False
        try:
            yield {"type": "start", "model": model}
            async for event in _stream_model(api_key, model, system_prompt,
                                             turns, voice):
                emitted = True
                yield event
            return
        except Exception as exc:  # model retired, unavailable or transient
            last_error = exc
            if emitted:
                raise
            continue
    raise RuntimeError("Gemini Live unavailable: %s" % (last_error,))
