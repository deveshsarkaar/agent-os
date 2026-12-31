"""Avatar lip-sync events derived from TTS audio chunks (M2).

The avatar renderer should never guess mouth movement from text: it
consumes a timestamped event stream computed from the *actual* TTS
PCM that is about to play.  One event per 40 ms window:

.. code-block:: json

    {"v": 1, "type": "lipsync", "seq": 12, "t_ms": 480, "dur_ms": 40,
     "amplitude": 0.62, "mouth_open": 0.58, "viseme": "open"}

``amplitude`` is smoothed RMS (fast attack, slower release, so the
mouth opens promptly and closes naturally); ``mouth_open`` is the
renderer-ready 0..1 opening.  ``viseme`` is an honest *heuristic*
class from energy + zero-crossing rate -- silence / closed / open /
wide / fricative -- not phoneme recognition.  It is good enough for
a talking-head mouth; claiming phoneme accuracy would need a forced
aligner, which this is not.

Timestamps are monotonic within a stream and ``seq`` increases by
one, so a renderer can drop late events and detect gaps.  Publishing
these over the LiveKit data channel is SDK glue in
:mod:`app.voice.worker.entrypoint`; this module is stdlib-only and
fully tested on synthetic audio.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

from .audio import (FRAME_BYTES, SAMPLE_RATE, SAMPLE_WIDTH, FrameSplitter,
                    ensure_16k_mono, peak_amplitude, rms_dbfs,
                    zero_crossing_rate)

SCHEMA_VERSION = 1
WINDOW_MS = 40
WINDOW_BYTES = SAMPLE_RATE * WINDOW_MS // 1000 * SAMPLE_WIDTH

VISEMES = ("silence", "closed", "open", "wide", "fricative")
_SILENCE_DBFS = -45.0
_FRICATIVE_ZCR = 0.25


@dataclass(frozen=True)
class LipSyncEvent:
    seq: int
    t_ms: int
    dur_ms: int
    amplitude: float
    mouth_open: float
    viseme: str

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        return {"v": SCHEMA_VERSION, "type": "lipsync", **data}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), separators=(",", ":"))


def classify_viseme(pcm: bytes) -> str:
    """Heuristic mouth class for one window of contract PCM."""
    level = rms_dbfs(pcm)
    if level < _SILENCE_DBFS:
        return "silence"
    if zero_crossing_rate(pcm) >= _FRICATIVE_ZCR:
        return "fricative"
    peak = peak_amplitude(pcm)
    if peak >= 0.5:
        return "open"
    if peak >= 0.18:
        return "wide"
    return "closed"


class LipSyncEmitter:
    """Feed TTS chunks (any rate/channels); get lip-sync events.

    ``start_ms`` anchors the first chunk on the caller's playback
    clock; later chunks continue from the previous window end, so
    timestamps never go backwards even if chunks arrive irregularly.
    """

    def __init__(self, window_ms: int = WINDOW_MS) -> None:
        if window_ms <= 0 or (SAMPLE_RATE * window_ms // 1000) == 0:
            raise ValueError("window_ms must be positive")
        self.window_ms = window_ms
        self._splitter = FrameSplitter(
            SAMPLE_RATE * window_ms // 1000 * SAMPLE_WIDTH)
        self._seq = 0
        self._next_t_ms: Optional[int] = None
        self._smoothed = 0.0
        self.events_emitted = 0

    def feed_tts_chunk(self, pcm: bytes, sample_rate: int = SAMPLE_RATE,
                       channels: int = 1,
                       start_ms: Optional[int] = None
                       ) -> List[LipSyncEvent]:
        normalised = ensure_16k_mono(pcm, sample_rate, channels)
        if self._next_t_ms is None:
            self._next_t_ms = max(0, start_ms or 0)
        elif start_ms is not None:
            # Never rewind: a late/early chunk continues the stream.
            self._next_t_ms = max(self._next_t_ms, start_ms)
        return [self._event(window)
                for window in self._splitter.feed(normalised)]

    def flush(self) -> List[LipSyncEvent]:
        """Emit the buffered tail (padded) plus a closing silence."""
        events = []
        tail = self._splitter.flush()
        if tail is not None:
            events.append(self._event(tail))
        if self._next_t_ms is not None:
            events.append(self._event(bytes(WINDOW_BYTES)))
        return events

    def reset(self) -> None:
        self._splitter = FrameSplitter(self._splitter.frame_bytes)
        self._seq = 0
        self._next_t_ms = None
        self._smoothed = 0.0
        self.events_emitted = 0

    def _event(self, window: bytes) -> LipSyncEvent:
        assert self._next_t_ms is not None
        level = rms_dbfs(window)
        raw = 0.0 if level == float("-inf") else min(
            1.0, 10 ** ((level + 45.0) / 45.0)) if level > -45 else 0.0
        # Fast attack, slower release: mouth opens on the syllable,
        # closes over the following windows instead of snapping shut.
        if raw > self._smoothed:
            self._smoothed = raw
        else:
            self._smoothed = self._smoothed * 0.55 + raw * 0.45
        viseme = classify_viseme(window)
        mouth_open = 0.0 if viseme == "silence" else round(
            min(1.0, self._smoothed), 4)
        event = LipSyncEvent(
            seq=self._seq, t_ms=self._next_t_ms, dur_ms=self.window_ms,
            amplitude=round(min(1.0, self._smoothed), 4),
            mouth_open=mouth_open, viseme=viseme)
        self._seq += 1
        self._next_t_ms += self.window_ms
        self.events_emitted += 1
        return event


# Re-exported for callers sizing buffers without importing audio.
__all__ = ["FRAME_BYTES", "LipSyncEmitter", "LipSyncEvent",
           "SCHEMA_VERSION", "VISEMES", "WINDOW_BYTES", "WINDOW_MS",
           "classify_viseme"]
