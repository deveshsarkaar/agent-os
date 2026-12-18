import base64
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.voice.agent import AGENT_PROMPT
from app.voice.livekit import TTL_SECONDS, issue_token, load_config
from app.voice.routes import router

EXPECTED_GRANT = {
    "roomJoin": True,
    "room": "r1",
    "canPublish": True,
    "canSubscribe": True,
    "canPublishData": True,
}


@pytest.fixture()
def voice_client():
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        yield client


def decode(token):
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))


def test_unconfigured_503(voice_client, monkeypatch):
    for name in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"):
        monkeypatch.delenv(name, raising=False)
    assert voice_client.get("/api/voice/token").status_code == 503
    assert load_config({}).configured is False


def test_partially_configured_503(voice_client, monkeypatch):
    monkeypatch.setenv("LIVEKIT_URL", "wss://example.livekit.cloud")
    monkeypatch.delenv("LIVEKIT_API_KEY", raising=False)
    monkeypatch.delenv("LIVEKIT_API_SECRET", raising=False)
    assert voice_client.get("/api/voice/token").status_code == 503


def test_missing_secret_only_503(voice_client, monkeypatch):
    monkeypatch.setenv("LIVEKIT_URL", "wss://example.livekit.cloud")
    monkeypatch.setenv("LIVEKIT_API_KEY", "test-key")
    monkeypatch.delenv("LIVEKIT_API_SECRET", raising=False)
    assert voice_client.get("/api/voice/token").status_code == 503


def test_configured_token_15_minute_ttl(voice_client, monkeypatch):
    monkeypatch.setenv("LIVEKIT_URL", "wss://example.livekit.cloud")
    monkeypatch.setenv("LIVEKIT_API_KEY", "test-key")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "test-secret")
    resp = voice_client.get("/api/voice/token", params={"room": "r1", "identity": "caller-1"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["url"] == "wss://example.livekit.cloud"
    assert body["expires_in"] == 900 == TTL_SECONDS
    claims = decode(body["token"])
    assert claims["iss"] == "test-key" and claims["sub"] == "caller-1"
    assert claims["exp"] - claims["iat"] == 900
    assert claims["video"] == EXPECTED_GRANT


def test_issue_token_grant_and_ttl_directly():
    claims = decode(issue_token("test-key", "test-secret", "r1", "caller-1", now=1_700_000_000))
    assert claims["iat"] == 1_700_000_000
    assert claims["exp"] - claims["iat"] == 900
    assert claims["video"] == EXPECTED_GRANT


def test_agent_prompt_scope_and_refusals():
    prompt = AGENT_PROMPT.lower()
    for word in ("inform", "qualify", "book"):
        assert word in prompt
    for word in ("price", "discount", "approval", "refuse", "escalate", "human"):
        assert word in prompt
