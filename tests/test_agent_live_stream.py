"""M-PROD-15: Gemini Live NDJSON stream + history fold-in. No network."""
import asyncio
import base64
import json

from app.agents import live_stream, routes as agent_routes
from tests.test_agent_voice_ask import _tenant_with_agent


class FakeSession:
    """Async fake Live session: records turns, replays canned responses."""

    def __init__(self, responses):
        self.responses = responses
        self.sent = []
        self.closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        self.closed = True

    async def send_client_content(self, turns, turn_complete):
        self.sent.append((turns, turn_complete))

    async def receive(self):
        for response in self.responses:
            yield response


def _resp(text=None, audio=None, complete=False):
    server = {}
    if text:
        server["output_transcription"] = {"text": text}
    if audio:
        server["model_turn"] = {"parts": [
            {"inline_data": {"data": audio, "mime_type": "audio/pcm"}}]}
    if complete:
        server["turn_complete"] = True
    return {"server_content": server}


def _events(resp):
    return [json.loads(line) for line in resp.text.splitlines() if line]


def test_stream_audio_text_done_order_and_history(client, monkeypatch):
    h, agent_id = _tenant_with_agent(client)
    fake = FakeSession([_resp(audio=b"\x01\x02"), _resp(text="Namaste, "),
                        _resp(audio=b"\x03\x04", text="main hoon."),
                        _resp(complete=True)])
    seen = {}

    def fake_connect(api_key, model, instruction, voice):
        seen.update(model=model, instruction=instruction, voice=voice)
        assert api_key == "test-key-not-real"
        return fake

    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.delenv("GEMINI_LIVE_MODEL", raising=False)
    monkeypatch.setattr(live_stream, "_connect", fake_connect)
    history = [{"role": "user", "text": "Pehla sawaal"},
               {"role": "assistant", "text": "Pehla jawab"},
               {"role": "system", "text": "ignore me"},
               {"role": "user", "text": "   "}, "garbage"]
    resp = client.post("/api/agents/%d/ask/stream" % agent_id, headers=h,
                       json={"text": "Aaj ka status?", "language": "hinglish",
                             "history": history})
    assert resp.status_code == 200, resp.text
    assert resp.headers["x-accel-buffering"] == "no"
    assert resp.headers["cache-control"] == "no-cache"
    events = _events(resp)
    assert [e["type"] for e in events] == ["audio", "text", "audio",
                                           "text", "done"]
    assert base64.b64decode(events[0]["audio_base64"]) == b"\x01\x02"
    assert events[0]["rate"] == 24000
    assert events[-1]["answer"] == "Namaste, main hoon."
    assert events[-1]["model"] == "gemini-live-1"
    assert "test-key-not-real" not in resp.text
    # History replayed first (sanitized), then the real question.
    assert [t[0][0]["role"] for t in fake.sent] == ["user", "model", "user"]
    assert [t[1] for t in fake.sent] == [False, False, True]
    assert "Aaj ka status?" in fake.sent[-1][0][0]["parts"][0]["text"]
    assert fake.closed


def test_stream_missing_key_graceful_error_event(client, monkeypatch):
    h, agent_id = _tenant_with_agent(client)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI", raising=False)
    resp = client.post("/api/agents/%d/ask/stream" % agent_id, headers=h,
                       json={"text": "Hello", "language": "en"})
    assert resp.status_code == 200, resp.text
    events = _events(resp)
    assert len(events) == 1 and events[0]["type"] == "error"
    assert events[0]["fallback"] == "/api/agents/%d/ask" % agent_id


def test_stream_package_unavailable_graceful(client, monkeypatch):
    h, agent_id = _tenant_with_agent(client)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")

    def boom(*args):
        raise ImportError("no google-genai")

    monkeypatch.setattr(live_stream, "_connect", boom)
    resp = client.post("/api/agents/%d/ask/stream" % agent_id, headers=h,
                       json={"text": "Hello"})
    assert resp.status_code == 200
    assert _events(resp)[0]["type"] == "error"


def test_stream_tenant_isolation_and_validation(client, monkeypatch):
    h, agent_id = _tenant_with_agent(client)
    h2, _other = _tenant_with_agent(client)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI", raising=False)
    assert client.post("/api/agents/%d/ask/stream" % agent_id, headers=h2,
                       json={"text": "Hello"}).status_code == 404
    assert client.post("/api/agents/%d/ask/stream" % agent_id, headers=h,
                       json={"text": "  "}).status_code == 422


def test_ask_history_passed_and_capped(client, monkeypatch):
    h, agent_id = _tenant_with_agent(client)
    seen = {}

    def fake_answer(api_key, ctx, text, language, history=None):
        seen["history"] = history
        return "Jawab."

    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(agent_routes, "gemini_answer", fake_answer)
    monkeypatch.setattr(agent_routes, "gemini_tts",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError()))
    history = [{"role": "user" if i % 2 == 0 else "assistant",
                "text": "turn %d" % i} for i in range(20)]
    resp = client.post("/api/agents/%d/ask" % agent_id, headers=h,
                       json={"text": "Aur batao", "history": history})
    assert resp.status_code == 200, resp.text
    assert resp.json()["answer"] == "Jawab."
    assert len(seen["history"]) == 12
    assert seen["history"][0]["text"] == "turn 8"
    # Malformed history never breaks /ask.
    resp = client.post("/api/agents/%d/ask" % agent_id, headers=h,
                       json={"text": "Aur batao", "history": "nope"})
    assert resp.status_code == 200
    assert seen["history"] == []


def test_sanitize_history_caps_and_roles():
    raw = [{"role": "USER", "text": "x" * 5000},
           {"role": "assistant", "text": "ok"},
           {"role": "tool", "text": "drop"}]
    out = live_stream.sanitize_history(raw)
    assert [t["role"] for t in out] == ["user", "assistant"]
    assert len(out[0]["text"]) == 1000
    assert live_stream.sanitize_history(None) == []
    assert live_stream.sanitize_history({"role": "user"}) == []


def test_stream_disconnect_stops_and_closes():
    fake = FakeSession([_resp(audio=b"\x01"), _resp(text="late"),
                        _resp(complete=True)])

    class Gone:
        async def is_disconnected(self):
            return True

    async def collect():
        lines = []
        async for line in live_stream.stream_live_answer(
                agent_id=1, api_key="k", instruction="i", voice="Kore",
                text="hi", context={}, history=[], request=Gone(),
                model="gemini-live-1"):
            lines.append(line)
        return lines

    import unittest.mock as mock
    with mock.patch.object(live_stream, "_connect", return_value=fake):
        lines = asyncio.run(collect())
    assert lines == []  # stopped before emitting, session closed
    assert fake.closed


def test_stream_empty_answer_honest_done(client, monkeypatch):
    h, agent_id = _tenant_with_agent(client)
    fake = FakeSession([_resp(complete=True)])
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(live_stream, "_connect", lambda *a: fake)
    resp = client.post("/api/agents/%d/ask/stream" % agent_id, headers=h,
                       json={"text": "Hello"})
    events = _events(resp)
    assert events == [{"type": "done", "answer": "", "transcript": "",
                       "model": "gemini-live-1"}]
