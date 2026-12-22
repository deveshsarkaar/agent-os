"""MUSE-VOICE-02: named agent answers in its own voice on LiveKit."""
import asyncio
import base64
import json

import pytest

from app.voice import agent as voice_agent
from app.voice.agent import Broker, select_speaker
from app.voice.named import (LIVEKIT_TTS_VOICES, AgentResolutionError,
                             build_instructions, demo_tenant_id,
                             livekit_tts_voice, parse_room_metadata,
                             resolve_agent, room_metadata)
from app.voice.profiles import VOICE_OPTIONS


@pytest.fixture()
def livekit_env(monkeypatch):
    monkeypatch.setenv("LIVEKIT_URL", "wss://example.livekit.cloud")
    monkeypatch.setenv("LIVEKIT_API_KEY", "test-key")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "test-secret")


def decode(token):
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))


def _employee(client, name):
    body = client.get("/api/company/workforce?limit=200").json()
    row = next(e for e in body["employees"] if e["name"] == name)
    return int(row["id"].removeprefix("ag_")), row


def test_token_without_agent_unchanged(client, livekit_env):
    resp = client.get("/api/voice/token", params={"room": "r1"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "agent" not in body
    claims = decode(body["token"])
    assert "metadata" not in claims and "roomConfig" not in claims
    assert claims["video"]["room"] == "r1"


def test_token_resolves_agent_by_id_name_and_first_name(client, livekit_env):
    amit_id, amit = _employee(client, "Amit")
    for selector in (str(amit_id), "amit", "AMIT"):
        resp = client.get("/api/voice/token", params={"agent": selector})
        assert resp.status_code == 200, resp.text
        agent = resp.json()["agent"]
        assert agent == {"id": amit_id, "name": "Amit",
                         "role": amit["role"],
                         "department": amit["department"],
                         "gender": "male", "voice": amit["voice"]}
        claims = decode(resp.json()["token"])
        metadata = json.loads(claims["roomConfig"]["metadata"])
        assert metadata == {"agent_id": amit_id, "agent_name": "Amit"}
        assert json.loads(claims["metadata"]) == metadata


def test_token_unknown_agent_404_and_blank_422(client, livekit_env):
    resp = client.get("/api/voice/token", params={"agent": "Zzzunknown"})
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"]
    assert client.get("/api/voice/token",
                      params={"agent": "999999"}).status_code == 404
    assert client.get("/api/voice/token",
                      params={"agent": "  "}).status_code == 422


def test_token_503_precedence_over_agent(client, monkeypatch):
    for name in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"):
        monkeypatch.delenv(name, raising=False)
    assert client.get("/api/voice/token",
                      params={"agent": "Amit"}).status_code == 503
    assert client.get("/api/voice/token",
                      params={"agent": "Zzzunknown"}).status_code == 503


def test_ambiguous_first_name_and_cross_tenant_never_leak(client, livekit_env):
    from app.db import SessionLocal
    from app.models import Agent, Tenant

    db = SessionLocal()
    created = []
    try:
        tenant_id = demo_tenant_id(db)
        other = Tenant(name="Other Co", slug="voice02-other")
        db.add(other)
        db.flush()
        rows = [Agent(tenant_id=tenant_id, name="Rahul Verma",
                      department="leads", role="caller"),
                Agent(tenant_id=tenant_id, name="Rahul Sharma",
                      department="leads", role="caller"),
                Agent(tenant_id=other.id, name="Uniqueother",
                      department="leads", role="caller")]
        db.add_all(rows)
        db.commit()
        created = [row.id for row in rows] + [("tenant", other.id)]
        # ambiguous first name -> 404, full name and id still work
        resp = client.get("/api/voice/token", params={"agent": "rahul"})
        assert resp.status_code == 404
        assert "ambiguous" in resp.json()["detail"]
        assert client.get("/api/voice/token", params={
            "agent": "rahul verma"}).status_code == 200
        # other tenant's agent is invisible by name and by id
        assert client.get("/api/voice/token", params={
            "agent": "Uniqueother"}).status_code == 404
        assert client.get("/api/voice/token", params={
            "agent": str(rows[2].id)}).status_code == 404
        with pytest.raises(AgentResolutionError):
            resolve_agent(db, tenant_id, "Uniqueother")
    finally:
        for item in created:
            if isinstance(item, tuple):
                row = db.get(Tenant, item[1])
            else:
                row = db.get(Agent, item)
            if row is not None:
                db.delete(row)
        db.commit()
        db.close()


def test_metadata_build_and_defensive_parse(client):
    from app.db import SessionLocal
    from app.models import Agent

    amit_id, _ = _employee(client, "Amit")
    db = SessionLocal()
    try:
        raw = room_metadata(db.get(Agent, amit_id))
    finally:
        db.close()
    assert parse_room_metadata(raw) == {"agent_id": amit_id,
                                        "agent_name": "Amit"}
    for bad in (None, "", "not json", "[]", "{}", '{"agent_id": "x"}',
                '{"agent_id": 1}', '{"agent_name": "Amit"}', 42):
        assert parse_room_metadata(bad) is None


def test_voice_mapping_keeps_gender_pools():
    for gender, pool in VOICE_OPTIONS.items():
        for voice in pool:
            mapped = livekit_tts_voice(voice)
            assert mapped == "hi-IN-Chirp3-HD-%s" % voice
            assert mapped == LIVEKIT_TTS_VOICES[voice]
    assert livekit_tts_voice("bogus") == LIVEKIT_TTS_VOICES["Kore"]


def test_instructions_grounded_and_refusals():
    profile = {"id": 7, "name": "Neha", "role": "qualifier",
               "department": "leads", "gender": "female", "voice": "Kore"}
    context = {"status": "working", "current_task": "calling leads",
               "tools": ["crm"], "today": {"leads": 3, "runs": 2,
                                           "approvals": 1}}
    text = build_instructions(profile, context, "real_estate")
    assert "You are Neha" in text and "leads department" in text
    assert "today leads 3" in text and "never invent" in text
    for word in ("price", "discount", "approval", "escalate", "human"):
        assert word in text.lower()
    unknown = build_instructions(profile, None, "")
    assert "unknown (-)" in unknown


def test_worker_default_nia_without_metadata():
    for raw in (None, "", "garbage", "{}"):
        speaker, voice = select_speaker(raw)
        assert isinstance(speaker, Broker)
        assert speaker.agent_id is None
        assert "You are Nia" in speaker.instructions
        assert voice is None


def test_worker_named_agent_from_metadata(client):
    amit_id, amit = _employee(client, "Amit")
    speaker, voice = select_speaker(json.dumps(
        {"agent_id": amit_id, "agent_name": "Amit"}))
    assert speaker.agent_id == amit_id
    assert "You are Amit" in speaker.instructions
    assert "You are Nia" not in speaker.instructions
    assert voice == livekit_tts_voice(amit["voice"])


def test_worker_unknown_agent_id_keeps_metadata_name(client):
    speaker, voice = select_speaker(json.dumps(
        {"agent_id": 999999, "agent_name": "Neha"}))
    assert speaker.agent_id == 999999
    assert "You are Neha" in speaker.instructions
    assert "unknown (-)" in speaker.instructions
    assert voice.startswith("hi-IN-Chirp3-HD-")


def test_tools_post_agent_id(monkeypatch):
    posted = []
    monkeypatch.setattr(voice_agent, "post",
                        lambda path, body: posted.append((path, body))
                        or {"id": 5})
    named = Broker(instructions="x", agent_id=7)
    asyncio.run(named.book_site_visit(None, "Sector 62", "tomorrow 11am",
                                      "Caller", "999"))
    asyncio.run(named.hand_over(None, "asked for human"))
    assert posted[0][1]["agent_id"] == 7
    assert posted[1][1]["agent_id"] == 7
    posted.clear()
    asyncio.run(Broker().hand_over(None, "risky"))
    assert posted[0][1]["agent_id"] is None
