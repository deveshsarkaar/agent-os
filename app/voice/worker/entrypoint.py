"""Worker entrypoint: SDK glue around the testable core (M2).

Run beside the API (deploy is Twin/owner's -- see
``docs/VOICE_WORKER_RUNBOOK.md``)::

    pip install -r requirements-voice.txt
    python -m app.voice.worker.entrypoint start

Everything LiveKit-shaped is imported lazily inside functions, so
the API, the health endpoint and the whole test suite import this
module with no SDK installed.  The session itself -- dispatch,
barge-in, lip-sync, counters -- lives in
:mod:`app.voice.worker.dispatch` and is driven here; speaker
selection reuses :func:`app.voice.agent.select_speaker` unchanged
(named agent from room metadata, else Nia).

Honest limits: this glue has never run against a live LiveKit room
or a real microphone from this repo's CI.  ``allow_interruptions``
is passed when the installed SDK accepts it and dropped (with the
session still starting) when it does not -- verify against the
deployed ``livekit-agents`` version on the deploy box, per runbook.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .dispatch import Dispatch, VoiceSession, parse_dispatch
from .health import worker_health
from .lipsync import LipSyncEvent

LIPSYNC_TOPIC = "avatar.lipsync"


def worker_config(env: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    """Non-secret worker settings (names/defaults only, no key values)."""
    source = os.environ if env is None else env
    return {
        # Empty agent_name = accept every dispatched room, matching the
        # existing app.voice.agent behaviour.  Set VOICE_WORKER_NAME to
        # pin this worker to explicit-dispatch rooms only.
        "agent_name": (source.get("VOICE_WORKER_NAME") or "").strip(),
        "api_base": (source.get("VOICE_API_BASE")
                     or "http://127.0.0.1:8000").strip(),
        "broker_name": (source.get("VOICE_BROKER_NAME")
                        or "Ghar Leads").strip(),
        "llm_model": (source.get("GEMINI_MODEL")
                      or "gemini-3.5-flash-lite").strip(),
        "health": worker_health(source),
    }


def dispatch_from_context(ctx: Any) -> Dispatch:
    """Pull room/job/participant metadata off a JobContext-shaped object."""
    room = getattr(ctx, "room", None)
    job = getattr(ctx, "job", None)
    participant_metadata = None
    participants = getattr(room, "remote_participants", None) or {}
    values = (participants.values() if isinstance(participants, dict)
              else participants)
    for participant in values:
        participant_metadata = getattr(participant, "metadata", None)
        if participant_metadata:
            break
    return parse_dispatch(
        room_metadata=getattr(room, "metadata", None),
        job_metadata=getattr(job, "metadata", None),
        participant_metadata=participant_metadata)


def publish_lipsync(room: Any, events: Sequence[LipSyncEvent]) -> int:
    """Publish lip-sync events on the data channel; returns count sent.

    Best-effort by design: a renderer that is not listening must
    never break the voice call, so publish failures are swallowed
    and reported only through the returned count.
    """
    participant = getattr(room, "local_participant", None)
    publish = getattr(participant, "publish_data", None)
    if publish is None or not events:
        return 0
    payload = json.dumps(
        [event.to_dict() for event in events],
        separators=(",", ":")).encode()
    try:
        publish(payload, topic=LIPSYNC_TOPIC)
    except TypeError:
        try:
            publish(payload)
        except Exception:  # noqa: BLE001 - best-effort channel
            return 0
    except Exception:  # noqa: BLE001 - best-effort channel
        return 0
    return len(events)


def _session_kwargs(sdk: Any, tts_voice: Optional[str],
                    env: Mapping[str, str]) -> Dict[str, Any]:
    """AgentSession kwargs; interruption knobs only if the SDK takes them."""
    tts_kwargs: Dict[str, Any] = {"language": "hi-IN"}
    if tts_voice:
        tts_kwargs["voice_name"] = tts_voice
    kwargs: Dict[str, Any] = {
        "stt": sdk.deepgram.STT(model="nova-3", language="multi"),
        "llm": sdk.google.LLM(
            model=env.get("GEMINI_MODEL", "gemini-3.5-flash-lite")),
        "tts": sdk.google.TTS(**tts_kwargs),
        "vad": sdk.silero.VAD.load(),
    }
    return kwargs


async def run_entrypoint(ctx: Any) -> VoiceSession:
    """One dispatched room: connect, speak as the dispatched agent.

    Returns the :class:`VoiceSession` so callers/tests can read its
    summary; the SDK path is only reached with the voice extra
    installed (imported lazily below).
    """
    from livekit.agents import AgentSession  # lazy: voice extra only
    from livekit.plugins import deepgram, google, silero

    from ..agent import select_speaker

    class _Sdk:  # minimal namespace for _session_kwargs
        pass

    sdk = _Sdk()
    sdk.deepgram, sdk.google, sdk.silero = deepgram, google, silero  # type: ignore[attr-defined]

    dispatch = dispatch_from_context(ctx)
    session_state = VoiceSession(dispatch)
    await ctx.connect()
    session_state.connected()
    room_metadata = getattr(getattr(ctx, "room", None), "metadata", None)
    speaker, tts_voice = select_speaker(room_metadata)
    kwargs = _session_kwargs(sdk, tts_voice, os.environ)
    try:
        session = AgentSession(allow_interruptions=True, **kwargs)
    except TypeError:
        # Older/newer SDK without the knob: Silero VAD still endpoints,
        # and our BargeInController contract is unchanged.
        session = AgentSession(**kwargs)
    await session.start(room=ctx.room, agent=speaker)
    session_state.activate()
    if dispatch.is_named and dispatch.corrected_from:
        greeting = (
            "Greet the caller in Hinglish as yourself. They asked for "
            "'%s', heard slightly wrong, so politely confirm your "
            "correct name out loud first (e.g. 'Main <your name> "
            "hoon'), then ask how you can help." % dispatch.corrected_from)
    elif dispatch.is_named:
        greeting = ("Greet the caller in Hinglish as yourself, say "
                    "your name, and ask how you can help.")
    else:
        greeting = ("Greet the caller in Hinglish and ask what they "
                    "are looking for.")
    await session.generate_reply(instructions=greeting)
    return session_state


def main(argv: Optional[List[str]] = None) -> None:
    """CLI: ``python -m app.voice.worker.entrypoint [start|dev]``."""
    try:
        from livekit import agents
    except ImportError:
        raise SystemExit(
            "livekit SDK is not installed in this environment. "
            "Install the voice extra first: "
            "pip install -r requirements-voice.txt "
            "(see docs/VOICE_WORKER_RUNBOOK.md).") from None
    config = worker_config()
    options_kwargs: Dict[str, Any] = {"entrypoint_fnc": run_entrypoint}
    if config["agent_name"]:
        options_kwargs["agent_name"] = config["agent_name"]
    agents.cli.run_app(agents.WorkerOptions(**options_kwargs))


if __name__ == "__main__":
    main()
