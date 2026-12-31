"""M2 worker audio contract, barge-in and lip-sync: synthetic frames only.

No microphone, no LiveKit, no network.  A 200 Hz sine at known
amplitude stands in for speech; digital silence stands in for quiet.
"""
import math
import struct

import pytest

from app.voice.worker.audio import (FRAME_BYTES, AudioFormatError,
                                    AudioFrame, FrameSplitter,
                                    ensure_16k_mono, peak_amplitude,
                                    rms_dbfs)
from app.voice.worker.barge_in import (LISTENING, SPEAKING,
                                       BargeInConfig, BargeInController)
from app.voice.worker.lipsync import LipSyncEmitter, classify_viseme


def sine(ms=20, rate=16000, freq=200, amp=0.5, channels=1):
    frames = rate * ms // 1000
    out = []
    for i in range(frames):
        value = int(32767 * amp * math.sin(2 * math.pi * freq * i / rate))
        out.extend([value] * channels)
    return struct.pack("<%dh" % len(out), *out)


SILENCE = bytes(FRAME_BYTES)
LOUD = sine(amp=0.5)          # ~-9 dBFS RMS: clearly speech
QUIET = sine(amp=0.001)       # ~-63 dBFS RMS: below every threshold


# -- audio contract -------------------------------------------------------

def test_frame_contract_is_16k_mono_20ms():
    frame = AudioFrame(LOUD)
    assert frame.duration_ms == 20
    assert len(LOUD) == FRAME_BYTES == 640
    with pytest.raises(AudioFormatError):
        AudioFrame(LOUD[:320])
    with pytest.raises(AudioFormatError):
        AudioFrame(LOUD, sample_rate=48000)


def test_levels_are_honest():
    assert rms_dbfs(SILENCE) == float("-inf")
    assert peak_amplitude(SILENCE) == 0.0
    assert -12 < rms_dbfs(LOUD) < -6
    assert rms_dbfs(QUIET) < -50


def test_ensure_16k_mono_resamples_and_downmixes():
    out48 = ensure_16k_mono(sine(ms=100, rate=48000), 48000)
    assert len(out48) == 1600 * 2  # 100 ms at 16 kHz
    out8 = ensure_16k_mono(sine(ms=100, rate=8000), 8000)
    assert len(out8) == 1600 * 2
    stereo = ensure_16k_mono(sine(ms=20, channels=2), 16000, channels=2)
    assert len(stereo) == FRAME_BYTES
    assert ensure_16k_mono(LOUD, 16000) == LOUD  # already contract


@pytest.mark.parametrize("pcm,rate,channels", [
    (b"", 16000, 1),                 # empty
    (b"\x00", 16000, 1),             # not sample-aligned
    (LOUD, 4000, 1),                 # rate too low
    (LOUD, 96000, 1),                # rate too high
    (LOUD, 16000, 3),                # channels unsupported
    (sine(ms=11000), 16000, 1),      # chunk over the 10 s feed limit
])
def test_ensure_16k_mono_rejects_bad_input(pcm, rate, channels):
    with pytest.raises(AudioFormatError):
        ensure_16k_mono(pcm, rate, channels)


def test_frame_splitter_buffers_and_flushes_tail():
    splitter = FrameSplitter()
    assert splitter.feed(LOUD[:100]) == []
    frames = splitter.feed(LOUD[100:] + LOUD)
    assert frames == [LOUD, LOUD]
    assert splitter.feed(LOUD[:200]) == []
    tail = splitter.flush()
    assert tail == LOUD[:200] + bytes(FRAME_BYTES - 200)
    assert splitter.flush() is None


# -- barge-in -------------------------------------------------------------

def _speaking_controller(**config_kwargs):
    interrupts = []
    controller = BargeInController(
        BargeInConfig(**config_kwargs), on_interrupt=interrupts.append)
    controller.start_listening()
    controller.tts_started()
    return controller, interrupts


def test_barge_in_fires_once_after_debounce():
    controller, interrupts = _speaking_controller()
    events = []
    for i in range(6):  # caller talks over the agent for 120 ms
        events.extend(controller.feed_mic_frame(LOUD, at_ms=i * 20))
    assert [e.kind for e in events] == ["barge_in"]
    assert events[0].at_ms == 40  # 3rd frame: 60 ms debounce
    assert len(interrupts) == 1
    assert controller.state == LISTENING
    assert controller.barge_ins == 1


def test_barge_in_ignores_clicks_and_quiet():
    controller, interrupts = _speaking_controller()
    events = []
    events += controller.feed_mic_frame(LOUD, at_ms=0)    # 20 ms click
    events += controller.feed_mic_frame(SILENCE, at_ms=20)
    for i in range(10):                                    # quiet room
        events += controller.feed_mic_frame(QUIET, at_ms=40 + i * 20)
    assert events == [] and interrupts == []
    assert controller.state == SPEAKING


def test_speech_start_and_end_while_listening():
    controller = BargeInController()
    controller.start_listening()
    kinds = []
    for i in range(4):
        kinds += [e.kind for e in controller.feed_mic_frame(LOUD, i * 20)]
    for i in range(12):
        kinds += [e.kind for e in
                  controller.feed_mic_frame(SILENCE, 80 + i * 20)]
    assert kinds == ["speech_start", "speech_end"]


def test_barge_in_cooldown_suppresses_then_allows():
    controller, interrupts = _speaking_controller(cooldown_ms=800)
    for i in range(3):
        controller.feed_mic_frame(LOUD, at_ms=i * 20)  # barge-in at 40
    controller.tts_started()  # agent resumes immediately
    events = []
    for i in range(3, 60):  # caller keeps talking over the agent
        events.extend(controller.feed_mic_frame(LOUD, at_ms=i * 20))
    # No second interrupt inside the cooldown; one once it expires
    # (first frame at/after 40+800=840 ms) while speech continues.
    assert [e.kind for e in events] == ["barge_in"]
    assert events[0].at_ms >= 840
    assert len(interrupts) == 2


def test_idle_controller_ignores_audio():
    controller = BargeInController()
    assert controller.feed_mic_frame(LOUD, at_ms=0) == []


# -- lip-sync -------------------------------------------------------------

def test_lipsync_events_schema_and_monotonic_time():
    emitter = LipSyncEmitter()
    events = emitter.feed_tts_chunk(sine(ms=200, amp=0.6), start_ms=1000)
    assert len(events) == 5  # 200 ms / 40 ms windows
    assert [e.seq for e in events] == [0, 1, 2, 3, 4]
    assert [e.t_ms for e in events] == [1000, 1040, 1080, 1120, 1160]
    assert all(e.dur_ms == 40 for e in events)
    assert all(0.0 < e.mouth_open <= 1.0 for e in events)
    assert all(e.viseme == "open" for e in events)
    payload = events[0].to_dict()
    assert payload["v"] == 1 and payload["type"] == "lipsync"
    assert set(payload) == {"v", "type", "seq", "t_ms", "dur_ms",
                            "amplitude", "mouth_open", "viseme"}


def test_lipsync_silence_closes_mouth_and_flush_ends_stream():
    emitter = LipSyncEmitter()
    emitter.feed_tts_chunk(sine(ms=80, amp=0.6))
    quiet = emitter.feed_tts_chunk(bytes(16000 * 2 * 80 // 1000))
    assert quiet[-1].viseme == "silence"
    assert quiet[-1].mouth_open == 0.0
    tail = emitter.flush()
    assert tail[-1].viseme == "silence" and tail[-1].mouth_open == 0.0
    seqs = [e.seq for e in quiet + tail]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)


def test_lipsync_accepts_other_rates_and_never_rewinds():
    emitter = LipSyncEmitter()
    first = emitter.feed_tts_chunk(sine(ms=100, rate=24000), 24000,
                                   start_ms=500)
    assert len(first) == 2  # 100 ms -> 2 full windows, 20 ms buffered
    second = emitter.feed_tts_chunk(sine(ms=100, amp=0.6), start_ms=0)
    assert second[0].t_ms > first[-1].t_ms  # start_ms=0 cannot rewind


def test_viseme_heuristic_classes():
    assert classify_viseme(SILENCE) == "silence"
    assert classify_viseme(sine(amp=0.8)) == "open"
    assert classify_viseme(sine(amp=0.3)) == "wide"
    assert classify_viseme(sine(amp=0.05)) == "closed"
    noise = struct.pack("<320h", *([12000, -12000] * 160))
    assert classify_viseme(noise) == "fricative"
