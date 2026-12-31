"""Named-agent dispatch parsing + voice session lifecycle (M2).

Dispatch: the token endpoint stamps ``{agent_id, agent_name, ...}``
into the room configuration metadata (participant metadata as
fallback; the LiveKit job metadata is a third source).  This module
resolves *who speaks* from those three sources in that priority
order, reusing the defensive parser in :mod:`app.voice.named` --
malformed metadata still means the default Nia broker, never a
crash and never a guessed agent.

Session: :class:`VoiceSession` is the testable lifecycle around one
call -- ``created -> connected -> active -> ending -> ended`` (or
``failed`` from anywhere) -- wiring the barge-in controller and the
lip-sync emitter together and counting what actually happened
(frames, interrupts, TTS milliseconds, lip-sync events).  The SDK
entrypoint drives it; tests drive it with synthetic frames and a
fake clock.  No LiveKit import here.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from ..named import parse_room_metadata
from .audio import FRAME_MS, FrameSplitter, ensure_16k_mono
from .barge_in import BargeInConfig, BargeInController, BargeInEvent
from .lipsync import LipSyncEmitter, LipSyncEvent

CREATED = "created"
CONNECTED = "connected"
ACTIVE = "active"
ENDING = "ending"
ENDED = "ended"
FAILED = "failed"

_TRANSITIONS: Dict[str, frozenset] = {
    CREATED: frozenset({CONNECTED, FAILED}),
    CONNECTED: frozenset({ACTIVE, ENDING, FAILED}),
    ACTIVE: frozenset({ENDING, FAILED}),
    ENDING: frozenset({ENDED, FAILED}),
    ENDED: frozenset(),
    FAILED: frozenset(),
}


class SessionStateError(RuntimeError):
    """Illegal session lifecycle transition."""


@dataclass(frozen=True)
class Dispatch:
    """Who answers this room; ``agent_id=None`` is the Nia default."""

    agent_id: Optional[int] = None
    agent_name: Optional[str] = None
    lead_id: Optional[int] = None
    corrected_from: Optional[str] = None
    source: str = "default"  # room | job | participant | default

    @property
    def is_named(self) -> bool:
        return self.agent_id is not None


def _lead_only(raw: Any) -> Optional[int]:
    """lead_id from metadata that carries no (valid) named agent."""
    import json

    if not isinstance(raw, str) or not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if isinstance(data, dict):
        lead_id = data.get("lead_id")
        if isinstance(lead_id, int) and not isinstance(lead_id, bool):
            return lead_id
    return None


def parse_dispatch(room_metadata: Any = None, job_metadata: Any = None,
                   participant_metadata: Any = None) -> Dispatch:
    """Resolve the speaker: room > job > participant > Nia default."""
    for source, raw in (("room", room_metadata), ("job", job_metadata),
                        ("participant", participant_metadata)):
        choice = parse_room_metadata(raw)
        if choice is not None:
            return Dispatch(agent_id=choice["agent_id"],
                            agent_name=choice["agent_name"],
                            lead_id=choice.get("lead_id"),
                            corrected_from=choice.get("corrected_from"),
                            source=source)
    for source, raw in (("room", room_metadata), ("job", job_metadata),
                        ("participant", participant_metadata)):
        lead_id = _lead_only(raw)
        if lead_id is not None:
            return Dispatch(lead_id=lead_id, source=source)
    return Dispatch()


class VoiceSession:
    """One call: lifecycle + barge-in + lip-sync + honest counters."""

    def __init__(self, dispatch: Optional[Dispatch] = None,
                 clock: Optional[Callable[[], float]] = None,
                 barge_in_config: Optional[BargeInConfig] = None,
                 on_interrupt: Optional[Callable[[BargeInEvent], None]]
                 = None) -> None:
        self.dispatch = dispatch or Dispatch()
        self._clock = clock or time.monotonic
        self.state = CREATED
        self._created_at = self._clock()
        self._ended_at: Optional[float] = None
        self.failure_reason: Optional[str] = None
        self.barge_in = BargeInController(barge_in_config, on_interrupt)
        self.lipsync = LipSyncEmitter()
        self._mic_splitter = FrameSplitter()
        self.mic_frames = 0
        self.tts_ms = 0

    # -- lifecycle --------------------------------------------------------
    def _move(self, target: str) -> None:
        if target not in _TRANSITIONS[self.state]:
            raise SessionStateError(
                "session cannot go %s -> %s" % (self.state, target))
        self.state = target
        if target in (ENDED, FAILED):
            self._ended_at = self._clock()
            self.barge_in.stop()

    def connected(self) -> None:
        self._move(CONNECTED)

    def activate(self) -> None:
        self._move(ACTIVE)
        self.barge_in.start_listening()

    def begin_ending(self) -> None:
        self._move(ENDING)

    def end(self) -> None:
        if self.state in (CONNECTED, ACTIVE):
            self._move(ENDING)
        self._move(ENDED)

    def fail(self, reason: str) -> None:
        self.failure_reason = reason
        self._move(FAILED)

    @property
    def duration_ms(self) -> int:
        end = self._ended_at if self._ended_at is not None else self._clock()
        return max(0, int((end - self._created_at) * 1000))

    # -- audio paths --------------------------------------------------------
    def _require_active(self) -> None:
        if self.state != ACTIVE:
            raise SessionStateError(
                "audio requires an active session, state is %s" % self.state)

    def feed_mic(self, pcm: bytes, sample_rate: int = 16000,
                 channels: int = 1, at_ms: Optional[int] = None
                 ) -> List[BargeInEvent]:
        """Mic chunk in (normalised, framed); barge-in events out."""
        self._require_active()
        normalised = ensure_16k_mono(pcm, sample_rate, channels)
        base = self.duration_ms if at_ms is None else at_ms
        events: List[BargeInEvent] = []
        for index, frame in enumerate(self._mic_splitter.feed(normalised)):
            self.mic_frames += 1
            events.extend(self.barge_in.feed_mic_frame(
                frame, base + index * FRAME_MS))
        return events

    def tts_started(self) -> None:
        self._require_active()
        self.barge_in.tts_started()

    def feed_tts(self, pcm: bytes, sample_rate: int = 16000,
                 channels: int = 1, start_ms: Optional[int] = None
                 ) -> List[LipSyncEvent]:
        """TTS chunk in; avatar lip-sync events out."""
        self._require_active()
        events = self.lipsync.feed_tts_chunk(
            pcm, sample_rate, channels, start_ms=start_ms)
        self.tts_ms += sum(event.dur_ms for event in events)
        return events

    def tts_stopped(self) -> List[LipSyncEvent]:
        """TTS finished/interrupted: close the mouth, back to listening."""
        self.barge_in.tts_stopped()
        return self.lipsync.flush()

    def summary(self) -> Dict[str, Any]:
        return {
            "state": self.state,
            "agent_id": self.dispatch.agent_id,
            "agent_name": self.dispatch.agent_name,
            "lead_id": self.dispatch.lead_id,
            "dispatch_source": self.dispatch.source,
            "duration_ms": self.duration_ms,
            "mic_frames": self.mic_frames,
            "barge_ins": self.barge_in.barge_ins,
            "tts_ms": self.tts_ms,
            "lipsync_events": self.lipsync.events_emitted,
            "failure_reason": self.failure_reason,
        }
