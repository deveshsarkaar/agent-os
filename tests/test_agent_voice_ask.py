import base64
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
    email = "voice-ask-%s@example.com" % uuid.uuid4().hex[:8]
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


def test_ask_returns_gemini_answer_and_tts_audio(client, monkeypatch):
    h, agent_id = _tenant_with_agent(client)
    seen = {}

    def fake_answer(api_key, ctx, text, language, history=None):
        seen["ctx"] = ctx
        seen["text"] = text
        return "Main %s hoon, aaj ka data dekh raha hoon." % ctx["agent"]

    def fake_tts(api_key, text, voice="Kore"):
        seen["tts_text"] = text
        seen["tts_voice"] = voice
        return base64.b64encode(b"RIFFfake-wav").decode(), "audio/wav"

    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(agent_routes, "gemini_answer", fake_answer)
    monkeypatch.setattr(agent_routes, "gemini_tts", fake_tts)
    resp = client.post("/api/agents/%d/ask" % agent_id, headers=h, json={
        "text": "Amit tu kya kar raha hai?", "language": "hinglish"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["answer"]
    assert body["audio_base64"]
    assert base64.b64decode(body["audio_base64"]) == b"RIFFfake-wav"
    assert body["audio_mime"] == "audio/wav"
    assert seen["ctx"]["today"].keys() == {"leads", "runs", "approvals"}
    assert seen["tts_voice"] in ("Puck", "Charon", "Fenrir", "Orus",
                                "Kore", "Aoede", "Leda", "Zephyr")
    assert agent_routes.TTS_MODEL == "gemini-3.8-flash-tts"
    assert agent_routes.TTS_VOICE == "Kore"


def test_ask_without_key_returns_text_and_null_audio(client, monkeypatch):
    h, agent_id = _tenant_with_agent(client)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    resp = client.post("/api/agents/%d/ask" % agent_id, headers=h, json={
        "text": "Aaj ke leads batao", "language": "hinglish"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["answer"]
    assert body["audio_base64"] is None
    assert body["audio_mime"] is None


def test_ask_tts_failure_still_returns_text(client, monkeypatch):
    h, agent_id = _tenant_with_agent(client)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(agent_routes, "gemini_answer",
                        lambda *a: "Hinglish jawab hai.")

    def boom(api_key, text, voice="Kore"):
        raise RuntimeError("tts down")

    monkeypatch.setattr(agent_routes, "gemini_tts", boom)
    resp = client.post("/api/agents/%d/ask" % agent_id, headers=h,
                       json={"text": "Kya haal hai?", "language": "hinglish"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["answer"] == "Hinglish jawab hai."
    assert resp.json()["audio_base64"] is None


def test_ask_other_tenant_agent_404_and_demo_read_only(client, monkeypatch):
    h, agent_id = _tenant_with_agent(client)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    # another tenant's token cannot ask this agent
    h2, _other_agent = _tenant_with_agent(client)
    resp = client.post("/api/agents/%d/ask" % agent_id, headers=h2,
                       json={"text": "Hello", "language": "en"})
    assert resp.status_code == 404, resp.text
    # demo mode: no token resolves demo tenant; this agent is not demo's
    with demo_mode(True):
        resp = client.post("/api/agents/%d/ask" % agent_id,
                           json={"text": "Hello", "language": "en"})
        assert resp.status_code == 404, resp.text
    # demo off: no token is 401
    with demo_mode(False):
        resp = client.post("/api/agents/%d/ask" % agent_id,
                           json={"text": "Hello", "language": "en"})
        assert resp.status_code == 401, resp.text


def test_speech_text_drops_repeated_lines_and_markup():
    spoken = agent_routes._speech_text("**नमस्ते।** 😀 नमस्ते। कैसे हैं?")
    assert spoken == "नमस्ते। कैसे हैं?"


def test_fallback_answer_is_spoken_hindi():
    ctx = {"agent": "Amit", "department": "leads", "role": "Senior Lead",
           "current_task": "", "tools": [],
           "today": {"leads": 0, "runs": 0, "approvals": 0}}
    out = agent_routes._fallback_answer(ctx, "Aaj kitne leads aaye?")
    assert "शून्य" in out
    assert "Amit" in out
