"""Audio pipeline contract for the real-time voice worker (M2).

One canonical format crosses every boundary in the worker -- mic in,
VAD/barge-in, TTS out, avatar lip-sync: **16 kHz, mono, signed 16-bit
little-endian PCM**, chopped into 20 ms frames (320 samples / 640
bytes).  Anything arriving in another shape is either normalised here
(downmix + linear resample) or rejected loudly; nothing downstream
guesses at sample rates.

Stdlib only: the API and the test suite import this without the
LiveKit SDK installed.  Latency of this normalisation is *unmeasured*
on real hardware -- it is O(n) per chunk with no allocation beyond
the output buffer, and the runbook says to measure it on the deploy
box before quoting any number.
"""
from __future__ import annotations

import math
import sys
from array import array
from dataclasses import dataclass
from typing import List

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2  # bytes, s16le
FRAME_MS = 20
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000  # 320
FRAME_BYTES = FRAME_SAMPLES * SAMPLE_WIDTH  # 640

MIN_INPUT_RATE = 8000
MAX_INPUT_RATE = 48000
MAX_CHUNK_MS = 10_000  # one feed() call may not carry >10 s of audio


class AudioFormatError(ValueError):
    """PCM that cannot be normalised to the 16 kHz mono contract."""


def _samples(pcm: bytes) -> array:
    """Decode s16le bytes to native int16 samples (validates length)."""
    if len(pcm) % SAMPLE_WIDTH:
        raise AudioFormatError(
            "pcm length %d is not a whole number of 16-bit samples"
            % len(pcm))
    out = array("h")
    out.frombytes(pcm)
    if sys.byteorder == "big":  # contract is little-endian on the wire
        out.byteswap()
    return out


def _encode(samples: array) -> bytes:
    if sys.byteorder == "big":
        samples = array("h", samples)
        samples.byteswap()
    return samples.tobytes()


def peak_amplitude(pcm: bytes) -> float:
    """Peak level as 0.0..1.0 of full scale (0.0 for empty input)."""
    if not pcm:
        return 0.0
    return max(abs(s) for s in _samples(pcm)) / 32768.0


def rms_dbfs(pcm: bytes) -> float:
    """RMS level in dBFS; silence/empty is -inf, never a fake number."""
    if not pcm:
        return float("-inf")
    samples = _samples(pcm)
    mean_sq = sum(s * s for s in samples) / len(samples)
    if mean_sq == 0:
        return float("-inf")
    return 20.0 * math.log10(math.sqrt(mean_sq) / 32768.0)


def zero_crossing_rate(pcm: bytes) -> float:
    """Sign changes per sample, 0.0..1.0 (fricatives run high)."""
    if len(pcm) < 2 * SAMPLE_WIDTH:
        return 0.0
    samples = _samples(pcm)
    crossings = sum(
        1 for a, b in zip(samples, samples[1:]) if (a < 0) != (b < 0))
    return crossings / (len(samples) - 1)


def ensure_16k_mono(pcm: bytes, sample_rate: int,
                    channels: int = 1) -> bytes:
    """Normalise PCM to the contract, or raise :class:`AudioFormatError`.

    Stereo is downmixed by averaging; other rates are linear-resampled
    to 16 kHz.  Linear interpolation is deliberately simple: it is a
    guard for odd device rates (8/24/44.1/48 kHz), not a mastering
    resampler, and the STT/VAD downstream does not need better.
    """
    if channels not in (1, 2):
        raise AudioFormatError("channels must be 1 or 2, got %r" % channels)
    if not (MIN_INPUT_RATE <= sample_rate <= MAX_INPUT_RATE):
        raise AudioFormatError(
            "sample_rate %r outside supported %d..%d Hz"
            % (sample_rate, MIN_INPUT_RATE, MAX_INPUT_RATE))
    if not pcm:
        raise AudioFormatError("empty pcm chunk")
    samples = _samples(pcm)
    if len(samples) % channels:
        raise AudioFormatError("pcm does not hold whole channel frames")
    duration_ms = len(samples) * 1000 // (sample_rate * channels)
    if duration_ms > MAX_CHUNK_MS:
        raise AudioFormatError(
            "chunk of %d ms exceeds the %d ms feed limit"
            % (duration_ms, MAX_CHUNK_MS))
    if channels == 2:
        samples = array("h", (
            (samples[i] + samples[i + 1]) // 2
            for i in range(0, len(samples), 2)))
    if sample_rate == SAMPLE_RATE:
        return _encode(samples)
    out_len = max(1, round(len(samples) * SAMPLE_RATE / sample_rate))
    ratio = sample_rate / SAMPLE_RATE
    out = array("h", bytes(2 * out_len))
    last = len(samples) - 1
    for i in range(out_len):
        pos = i * ratio
        lo = int(pos)
        hi = min(lo + 1, last)
        frac = pos - lo
        out[i] = int(samples[lo] * (1.0 - frac) + samples[hi] * frac)
    return _encode(out)


@dataclass(frozen=True)
class AudioFrame:
    """One contract frame: exactly ``FRAME_MS`` of 16 kHz mono PCM."""

    pcm: bytes
    sample_rate: int = SAMPLE_RATE
    channels: int = CHANNELS

    def __post_init__(self) -> None:
        if self.sample_rate != SAMPLE_RATE or self.channels != CHANNELS:
            raise AudioFormatError(
                "frame must be %d Hz mono, got %d Hz x%d"
                % (SAMPLE_RATE, self.sample_rate, self.channels))
        if len(self.pcm) != FRAME_BYTES:
            raise AudioFormatError(
                "frame must be %d bytes (%d ms), got %d"
                % (FRAME_BYTES, FRAME_MS, len(self.pcm)))

    @property
    def duration_ms(self) -> int:
        return FRAME_MS

    @property
    def rms_dbfs(self) -> float:
        return rms_dbfs(self.pcm)


class FrameSplitter:
    """Chop a PCM byte stream into exact contract frames.

    Leftover bytes stay buffered across feeds; :meth:`flush` returns
    the tail zero-padded to a full frame (or ``None`` when empty), so
    a stream never loses its last partial frame silently.
    """

    def __init__(self, frame_bytes: int = FRAME_BYTES) -> None:
        if frame_bytes <= 0 or frame_bytes % SAMPLE_WIDTH:
            raise AudioFormatError("frame_bytes must be positive and even")
        self.frame_bytes = frame_bytes
        self._buffer = bytearray()

    @property
    def buffered_bytes(self) -> int:
        return len(self._buffer)

    def feed(self, pcm: bytes) -> List[bytes]:
        if len(pcm) % SAMPLE_WIDTH:
            raise AudioFormatError("pcm length is not sample-aligned")
        self._buffer.extend(pcm)
        frames = []
        while len(self._buffer) >= self.frame_bytes:
            frames.append(bytes(self._buffer[:self.frame_bytes]))
            del self._buffer[:self.frame_bytes]
        return frames

    def flush(self) -> bytes | None:
        if not self._buffer:
            return None
        tail = bytes(self._buffer)
        self._buffer.clear()
        return tail + bytes(self.frame_bytes - len(tail))
