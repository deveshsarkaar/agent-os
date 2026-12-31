"""M2 worker dispatch, session lifecycle, health and entrypoint glue.

Offline: fake clock, fake room, synthetic audio.  The LiveKit SDK is
not installed in this environment, which is itself under test --
every module here must import and behave without it.
"""
import json
import math
import struct

import pytest

from app.voice.worker.dispatch import (Dispatch, SessionStateError,
                                       VoiceSession, parse_dispatch)
from app.voice.worker.entrypoint import (dispatch_from_context, main,
                                         publish_lipsync, worker_config)
from app.voice.worker.health import worker_health
from app.voice.worker.lipsync import LipSyncEmitter


def sine(ms=20, amp=0.5):
    frames = 16000 * ms // 1000
    return struct.pack("<%dh" % frames, *(
        int(32767 * amp * math.sin(2 * math.pi * 200 * i / 16000))
        for i in range(frames)))


NAMED = json.dumps({"agent_id": 7, "agent_name": "Neha", "lead_id": 3})


# -- dispatch -------------------------------------------------------------

def test_dispatch_priority_room_over_job_over_participant():
    other = json.dumps({"agent_id": 9, "agent_name": "Amit"})
    assert parse_dispatch(NAMED, other, other).agent_id == 7
    assert parse_dispatch(None, NAMED, other).source == "job"
    assert parse_dispatch("garbage", None, NAMED).source == "participant"
    named = parse_dispatch(NAMED)
    assert named.is_named and named.lead_id == 3


def test_dispatch_malformed_or_missing_means_nia_default():
    for raw in (None, "", "not json", "[]", '{"agent_id": "7"}',
                '{"agent_id": true, "agent_name": "Neha"}',
                '{"agent_id": 7, "agent_name": "  "}'):
        dispatch = parse_dispatch(raw)
        assert dispatch.agent_id is None and not dispatch.is_named
    lead_only = parse_dispatch('{"lead_id": 42}')
    assert lead_only.agent_id is None and lead_only.lead_id == 42


def test_dispatch_from_context_reads_room_and_participant():
    class Participant:
        metadata = NAMED

    class Room:
        metadata = None
        remote_participants = {"caller": Participant()}

    class Ctx:
        room = Room()
        job = None

    dispatch = dispatch_from_context(Ctx())
    assert dispatch.agent_name == "Neha" and dispatch.source == "participant"
    assert dispatch_from_context(object()).agent_id is None


# -- session lifecycle ----------------------------------------------------

def _active_session(now):
    session = VoiceSession(parse_dispatch(NAMED), clock=lambda: now[0])
    session.connected()
    session.activate()
    return session


def test_session_lifecycle_and_counters():
    now = [100.0]
    session = _active_session(now)
    session.tts_started()
    lipsync = session.feed_tts(sine(ms=200, amp=0.6))
    assert len(lipsync) == 5 and session.tts_ms == 200
    events = []
    for i in range(4):  # caller barges in over the TTS
        events.extend(session.feed_mic(sine(), at_ms=i * 20))
    assert [e.kind for e in events] == ["barge_in"]
    closing = session.tts_stopped()
    assert closing[-1].viseme == "silence"
    now[0] = 112.5
    session.end()
    summary = session.summary()
    assert summary["state"] == "ended"
    assert summary["agent_name"] == "Neha"
    assert summary["duration_ms"] == 12500
    assert summary["mic_frames"] == 4 and summary["barge_ins"] == 1
    assert summary["lipsync_events"] >= 6


def test_session_rejects_illegal_transitions_and_early_audio():
    session = VoiceSession(Dispatch())
    with pytest.raises(SessionStateError):
        session.activate()          # created -> active skips connected
    with pytest.raises(SessionStateError):
        session.feed_mic(sine())    # audio before active
    session.connected()
    session.fail("room closed")
    assert session.summary()["failure_reason"] == "room closed"
    with pytest.raises(SessionStateError):
        session.end()               # failed is terminal


def test_session_mic_normalises_48k_input():
    now = [0.0]
    session = _active_session(now)
    frames48 = struct.pack("<960h", *(
        int(16000 * math.sin(2 * math.pi * 200 * i / 48000))
        for i in range(960)))  # 20 ms at 48 kHz
    session.feed_mic(frames48, sample_rate=48000, at_ms=0)
    assert session.mic_frames == 1


# -- health ---------------------------------------------------------------

def test_health_liveness_always_ok_readiness_gates_on_config_and_sdk():
    empty = worker_health({})
    assert empty["liveness"] == {"status": "ok"}
    assert empty["readiness"]["status"] == "not_ready"
    assert empty["readiness"]["missing_env"] == [
        "LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"]
    # Config complete but SDK absent in this env -> still not ready,
    # and the missing modules are named.
    env = {"LIVEKIT_URL": "wss://example.livekit.cloud",
           "LIVEKIT_API_KEY": "APItestkey123",
           "LIVEKIT_API_SECRET": "supersecretvalue"}
    health = worker_health(env, active_sessions=2)
    assert health["readiness"]["missing_env"] == []
    assert "livekit.agents" in health["readiness"]["missing_modules"]
    assert health["active_sessions"] == 2


def test_health_never_leaks_secret_values():
    env = {"LIVEKIT_URL": "wss://example.livekit.cloud",
           "LIVEKIT_API_KEY": "APItestkey123",
           "LIVEKIT_API_SECRET": "supersecretvalue"}
    blob = json.dumps(worker_health(env))
    assert "supersecretvalue" not in blob
    assert "APItestkey123" not in blob
    assert "example.livekit.cloud" not in blob


def test_health_endpoint_probes(client):
    live = client.get("/api/voice/worker/health", params={"probe": "live"})
    assert live.status_code == 200 and live.json() == {"status": "ok"}
    full = client.get("/api/voice/worker/health")
    assert full.status_code == 200
    body = full.json()
    assert body["liveness"]["status"] == "ok"
    assert set(body["readiness"]["config_present"]) == {
        "LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"}
    ready = client.get("/api/voice/worker/health", params={"probe": "ready"})
    # SDK absent in the API/test env, so readiness must be honest 503.
    assert ready.status_code == 503
    assert ready.json()["status"] == "not_ready"
    bad = client.get("/api/voice/worker/health", params={"probe": "nope"})
    assert bad.status_code == 422


# -- entrypoint glue ------------------------------------------------------

def test_worker_config_defaults_and_no_secrets():
    config = worker_config({"VOICE_WORKER_NAME": " named-agents "})
    assert config["agent_name"] == "named-agents"
    assert config["api_base"] == "http://127.0.0.1:8000"
    assert "supersecret" not in json.dumps(config)


def test_main_without_sdk_exits_with_install_hint():
    with pytest.raises(SystemExit, match="requirements-voice"):
        main()


def test_publish_lipsync_best_effort_with_fake_room():
    events = LipSyncEmitter().feed_tts_chunk(sine(ms=80, amp=0.6))
    sent = {}

    class Participant:
        def publish_data(self, payload, topic=None):
            sent["payload"] = json.loads(payload)
            sent["topic"] = topic

    class Room:
        local_participant = Participant()

    assert publish_lipsync(Room(), events) == len(events)
    assert sent["topic"] == "avatar.lipsync"
    assert sent["payload"][0]["type"] == "lipsync"

    class Broken:
        def publish_data(self, payload, topic=None):
            raise RuntimeError("channel closed")

    class BrokenRoom:
        local_participant = Broken()

    assert publish_lipsync(BrokenRoom(), events) == 0  # never raises
    assert publish_lipsync(object(), events) == 0
    assert publish_lipsync(Room(), []) == 0
