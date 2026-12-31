"""Barge-in controller: the caller can interrupt the agent mid-sentence.

A small deterministic state machine over contract audio frames
(:mod:`app.voice.worker.audio`).  Energy VAD with three guards that
keep it from firing on noise:

- **threshold** -- a frame counts as speech only above
  ``threshold_dbfs`` RMS (default -35 dBFS);
- **debounce** -- ``min_speech_frames`` consecutive speech frames
  (default 3 x 20 ms = 60 ms) before an interrupt, so a click or a
  cough does not cut the agent off;
- **cooldown** -- after a barge-in, further interrupts are suppressed
  for ``cooldown_ms`` so one interruption cannot retrigger itself.

States: ``idle`` -> ``listening`` (caller may speak) <-> ``speaking``
(agent TTS playing; caller speech here is a barge-in).  The interrupt
itself is delivered through the ``on_interrupt`` callback exactly
once per barge-in; the SDK glue stops TTS there.  Silero VAD in the
LiveKit session remains the primary endpointing signal -- this
controller is the testable contract for *when* we interrupt, and it
runs identically on synthetic frames in tests.  Real-mic behaviour
(echo, room noise) is unmeasured until the deploy box hears a mic.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Optional

from .audio import FRAME_MS, rms_dbfs

IDLE = "idle"
LISTENING = "listening"
SPEAKING = "speaking"


@dataclass(frozen=True)
class BargeInEvent:
    kind: str  # "barge_in" | "speech_start" | "speech_end"
    at_ms: int
    rms_dbfs: float


@dataclass(frozen=True)
class BargeInConfig:
    threshold_dbfs: float = -35.0
    min_speech_frames: int = 3
    hangover_frames: int = 10  # silence frames before speech_end
    cooldown_ms: int = 800

    def __post_init__(self) -> None:
        if self.min_speech_frames < 1 or self.hangover_frames < 1:
            raise ValueError("frame counts must be >= 1")
        if self.cooldown_ms < 0:
            raise ValueError("cooldown_ms must be >= 0")


class BargeInController:
    """Feed mic frames; get events; interrupt TTS via the callback."""

    def __init__(self, config: Optional[BargeInConfig] = None,
                 on_interrupt: Optional[Callable[[BargeInEvent], None]]
                 = None) -> None:
        self.config = config or BargeInConfig()
        self.on_interrupt = on_interrupt
        self.state = IDLE
        self.barge_ins = 0
        self._speech_run = 0
        self._silence_run = 0
        self._in_speech = False
        self._last_barge_in_ms: Optional[int] = None

    # -- session/TTS lifecycle -------------------------------------------
    def start_listening(self) -> None:
        self.state = LISTENING
        self._reset_runs()

    def tts_started(self) -> None:
        self.state = SPEAKING
        self._reset_runs()

    def tts_stopped(self) -> None:
        if self.state == SPEAKING:
            self.state = LISTENING
        self._reset_runs()

    def stop(self) -> None:
        self.state = IDLE
        self._reset_runs()

    def _reset_runs(self) -> None:
        self._speech_run = 0
        self._silence_run = 0
        self._in_speech = False

    # -- mic path ---------------------------------------------------------
    def feed_mic_frame(self, pcm: bytes, at_ms: int) -> List[BargeInEvent]:
        """One 20 ms contract frame in; zero or more events out."""
        if self.state == IDLE:
            return []
        level = rms_dbfs(pcm)
        events: List[BargeInEvent] = []
        if level >= self.config.threshold_dbfs:
            self._speech_run += 1
            self._silence_run = 0
        else:
            self._silence_run += 1
            self._speech_run = 0

        speech_confirmed = self._speech_run >= self.config.min_speech_frames
        if speech_confirmed and self.state == SPEAKING \
                and self._cooldown_over(at_ms):
            # Also fires mid-speech when the cooldown expires while the
            # caller is still talking over the agent.
            self._in_speech = True
            event = BargeInEvent("barge_in", at_ms, level)
            self.barge_ins += 1
            self._last_barge_in_ms = at_ms
            # The caller owns the floor now; TTS glue stops audio in
            # the callback, the state flips immediately so the same
            # speech cannot interrupt twice.
            self.state = LISTENING
            events.append(event)
            if self.on_interrupt is not None:
                self.on_interrupt(event)
        elif speech_confirmed and not self._in_speech:
            self._in_speech = True
            if self.state == LISTENING:
                events.append(BargeInEvent("speech_start", at_ms, level))
            # While SPEAKING inside the cooldown the speech is tracked
            # silently; the barge-in above fires once cooldown expires.
        elif (self._in_speech
              and self._silence_run >= self.config.hangover_frames):
            self._in_speech = False
            events.append(BargeInEvent("speech_end", at_ms, level))
        return events

    def _cooldown_over(self, at_ms: int) -> bool:
        if self._last_barge_in_ms is None:
            return True
        return at_ms - self._last_barge_in_ms >= self.config.cooldown_ms

    @property
    def min_interrupt_ms(self) -> int:
        """Earliest a barge-in can fire after speech starts (debounce)."""
        return self.config.min_speech_frames * FRAME_MS
