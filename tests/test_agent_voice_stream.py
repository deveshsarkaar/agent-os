import base64
import json
import uuid
from contextlib import contextmanager

from app.agents import routes as agent_routes
from app.config import settings


@contextmanager
def demo_mode(value):
    old = settings.demo_mode
    object.__setattr__(settings, "demo_mode", value)
    try:
        yield
    finally:
        object.__setattr__(settings, "demo_mode", old)


def _tenant_with_agent(client):
    email = "voice-stream-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123", "company": "Voice Co",
        "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    h = {"Authorization": "Bearer " + resp.json()["token"]}
    name = "Voice Co %s" % uuid.uuid4().hex[:6]
    created = client.post("/api/tenants", headers=h,
                          json={"name": name, "pack_key": "clinic"})
    assert created.status_code == 200, created.text
    h = {**h, "X-Tenant-Id": str(created.json()["tenant_id"])}
    me = client.get("/api/tenants/me", headers=h)
    assert me.status_code == 200, me.text
    agents = me.json()["agents"]
    assert agents
    return h, agents[0]["id"]


def _events(response):
    return [json.loads(line) for line in response.text.splitlines()
            if line.strip()]


def test_ask_accepts_history_and_gives_it_to_the_model(client, monkeypatch):
    h, agent_id = _tenant_with_agent(client)
    seen = {}

    def fake_answer(api_key, ctx, text, language):
        seen["text"] = text
        return "Haan, wahi baat kar rahe the."

    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(agent_routes, "gemini_answer", fake_answer)
    monkeypatch.setattr(agent_routes, "gemini_tts",
                        lambda api_key, text, voice="Kore": (None, None))
    resp = client.post("/api/agents/%d/ask" % agent_id, headers=h, json={
        "text": "Aur usme kya hua?", "language": "hinglish",
        "history": [
            {"role": "user", "text": "Aaj wali video ka kya hua?"},
            {"role": "agent", "text": "Wo ho gayi."},
        ]})
    assert resp.status_code == 200, resp.text
    prompt_text = seen["text"]
    assert "Earlier in this same conversation" in prompt_text
    assert "Aaj wali video ka kya hua?" in prompt_text
    assert "Wo ho gayi." in prompt_text
    assert "Aur usme kya hua?" in prompt_text


def test_stream_emits_ready_audio_text_and_done(client, monkeypatch):
    h, agent_id = _tenant_with_agent(client)
    seen = {}

    async def fake_live(api_key, ctx, text, language, history=(),
                         voice=agent_routes.TTS_VOICE):
        seen["ctx"] = ctx
        seen["text"] = text
        seen["history"] = history
        seen["voice"] = voice
        yield {"type": "start", "model": "gemini-live-1"}
        yield {"type": "audio",
               "audio_base64": base64.b64encode(b"\x01\x02\x03").decode(),
               "audio_mime": "audio/pcm;rate=24000", "format": "pcm16"}
        yield {"type": "text", "text": "Namaste boss. "}
        yield {"type": "text", "text": "Kaam ho gaya."}
        yield {"type": "turn_complete"}

    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(agent_routes, "gemini_live_stream", fake_live)
    resp = client.post("/api/agents/%d/ask/stream" % agent_id, headers=h,
                       json={"text": "Kaam ho gaya?", "language": "hinglish",
                             "history": [
                                 {"role": "user", "text": "Pehla sawaal"},
                                 {"role": "assistant", "text": "Pehla jawab"},
                             ]})
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/x-ndjson")
    events = _events(resp)
    assert events[0]["type"] == "ready"
    assert events[0]["agent"]["id"] == agent_id
    assert events[0]["agent"]["voice"] in (
        "Puck", "Charon", "Fenrir", "Orus", "Kore", "Aoede", "Leda", "Zephyr")
    audio = [e for e in events if e["type"] == "audio"]
    assert len(audio) == 1
    assert base64.b64decode(audio[0]["audio_base64"]) == b"\x01\x02\x03"
    assert audio[0]["format"] == "pcm16"
    assert [e["text"] for e in events if e["type"] == "text"] == [
        "Namaste boss. ", "Kaam ho gaya."]
    assert events[-1]["type"] == "done"
    assert events[-1]["answer"] == "Namaste boss. Kaam ho gaya."
    assert events[-1]["model"] == "gemini-live-1"
    assert seen["history"] == [("user", "Pehla sawaal"),
                               ("model", "Pehla jawab")]
    assert seen["voice"] in ("Puck", "Charon", "Fenrir", "Orus",
                             "Kore", "Aoede", "Leda", "Zephyr")
    assert seen["ctx"]["today"].keys() == {"leads", "runs", "approvals"}


def test_stream_falls_back_when_live_open_fails(client, monkeypatch):
    h, agent_id = _tenant_with_agent(client)

    async def broken_live(api_key, ctx, text, language, history=(),
                          voice=agent_routes.TTS_VOICE):
        if False:
            yield {}
        raise RuntimeError("live unavailable")

    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(agent_routes, "gemini_live_stream", broken_live)
    monkeypatch.setattr(agent_routes, "gemini_answer",
                        lambda *args: "Fallback Hindi jawab.")
    fake_wav = b"RIFFfake-wav"
    monkeypatch.setattr(agent_routes, "gemini_tts", lambda *args: (
        base64.b64encode(fake_wav).decode(), "audio/wav"))
    resp = client.post("/api/agents/%d/ask/stream" % agent_id, headers=h,
                       json={"text": "Kya haal hai?", "language": "hinglish"})
    assert resp.status_code == 200, resp.text
    events = _events(resp)
    assert events[0]["type"] == "ready"
    assert [e["text"] for e in events if e["type"] == "text"] == [
        "Fallback Hindi jawab."]
    audio = [e for e in events if e["type"] == "audio"]
    assert len(audio) == 1
    assert audio[0]["format"] == "file"
    assert base64.b64decode(audio[0]["audio_base64"]) == fake_wav
    assert events[-1]["type"] == "done"
    assert events[-1]["model"] == "fallback"
    assert events[-1]["answer"] == "Fallback Hindi jawab."


def test_stream_without_key_returns_text_done(client, monkeypatch):
    h, agent_id = _tenant_with_agent(client)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI", raising=False)
    resp = client.post("/api/agents/%d/ask/stream" % agent_id, headers=h,
                       json={"text": "Aaj ka update?", "language": "hi"})
    assert resp.status_code == 200, resp.text
    events = _events(resp)
    assert [e["type"] for e in events] == ["ready", "text", "done"]
    assert events[-1]["model"] == "fallback"
    assert events[-1]["answer"]
    assert events[-1]["audio_mime"] is None


def test_stream_other_tenant_agent_is_404(client, monkeypatch):
    h, agent_id = _tenant_with_agent(client)
    _h2, _other = _tenant_with_agent(client)
    resp = client.post("/api/agents/%d/ask/stream" % agent_id,
                       headers=_h2, json={"text": "Hello", "language": "en"})
    assert resp.status_code == 404, resp.text


def test_clean_history_caps_turns_and_trims_text():
    turns = [agent_routes.HistoryTurn(role="user", text="  turn %d  " % i)
             for i in range(20)]
    cleaned = agent_routes._clean_history(turns)
    assert len(cleaned) == 12
    assert cleaned[0] == ("user", "turn 8")
    assert cleaned[-1] == ("user", "turn 19")
    assert agent_routes._question_with_history("now", []) == "now"
