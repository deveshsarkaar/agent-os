"""Real-time voice worker core (M2): stdlib-only, SDK stays lazy.

Named agents answer from the mic in real time: 16 kHz mono audio
contract (:mod:`.audio`), barge-in (:mod:`.barge_in`), avatar
lip-sync events (:mod:`.lipsync`), dispatch + session lifecycle
(:mod:`.dispatch`), health (:mod:`.health`) and the LiveKit
entrypoint glue (:mod:`.entrypoint`, lazy SDK imports only).
Deploy/runbook: ``docs/VOICE_WORKER_RUNBOOK.md``.
"""
from .audio import (FRAME_BYTES, FRAME_MS, SAMPLE_RATE, AudioFormatError,
                    AudioFrame, FrameSplitter, ensure_16k_mono, rms_dbfs)
from .barge_in import BargeInConfig, BargeInController, BargeInEvent
from .dispatch import Dispatch, SessionStateError, VoiceSession, parse_dispatch
from .health import worker_health
from .lipsync import LipSyncEmitter, LipSyncEvent, classify_viseme

__all__ = [
    "FRAME_BYTES", "FRAME_MS", "SAMPLE_RATE", "AudioFormatError",
    "AudioFrame", "BargeInConfig", "BargeInController", "BargeInEvent",
    "Dispatch", "FrameSplitter", "LipSyncEmitter", "LipSyncEvent",
    "SessionStateError", "VoiceSession", "classify_viseme",
    "ensure_16k_mono", "parse_dispatch", "rms_dbfs", "worker_health",
]
