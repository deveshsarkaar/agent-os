import asyncio
import secrets
import time
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.voice import routes


@pytest.fixture
def livekit_config(monkeypatch):
    config = {"key": secrets.token_hex(8), "secret": secrets.token_hex(32),
              "url": "wss://voice.example.invalid"}
    monkeypatch.setenv("LIVEKIT_API_KEY", config["key"])
    monkeypatch.setenv("LIVEKIT_API_SECRET", config["secret"])
    monkeypatch.setenv("LIVEKIT_URL", config["url"])
    return config


@pytest.mark.parametrize("missing", ["LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "LIVEKIT_URL"])
def test_token_is_unavailable_without_livekit_config(monkeypatch, livekit_config, missing):
    monkeypatch.delenv(missing)
    response = TestClient(create_app()).post("/api/voice/token")
    assert response.status_code == 503
    assert response.json() == {"detail": "voice channel is not configured"}


def test_configured_endpoint_refuses_unverified_room_and_identity(monkeypatch, livekit_config):
    mint = Mock(side_effect=AssertionError("must not mint without room authorization"))
    monkeypatch.setattr(routes, "_mint_token", mint)
    response = TestClient(create_app()).post(
        "/api/voice/token", params={"room": "other-room", "identity": "another-caller"},
    )
    assert response.status_code == 503
    assert response.json() == {"detail": "voice room authorization is not configured"}
    mint.assert_not_called()


def test_minter_signs_a_15_minute_room_join_token(livekit_config):
    api = pytest.importorskip("livekit.api")
    jwt = pytest.importorskip("jwt")
    before = int(time.time())
    result = routes._mint_token(**livekit_config, room="test-room", identity="test-caller")
    after = int(time.time())

    assert result["url"] == livekit_config["url"]
    assert result["room"] == "test-room"
    assert before <= result["issued_at"] <= after
    assert result["expires_in"] == 900
    claims = api.TokenVerifier(
        livekit_config["key"], livekit_config["secret"], leeway=timedelta(0),
    ).verify(result["token"])
    assert claims.identity == "test-caller"
    assert claims.video.room_join is True
    assert claims.video.room == "test-room"
    assert not claims.video.room_admin
    assert not claims.video.room_create
    assert not claims.video.room_list
    raw = jwt.decode(result["token"], livekit_config["secret"], algorithms=["HS256"])
    assert before <= raw["nbf"] <= after
    assert before + 900 <= raw["exp"] <= after + 900


@pytest.fixture
def voice_agent():
    return pytest.importorskip("app.voice.agent", exc_type=ModuleNotFoundError)


@pytest.mark.parametrize("text", ["Price kya hai?", "Is there a discount?", "Loan approval de do",
                                 "इसकी कीमत क्या है?", "छूट मिल सकती है?"])
def test_restricted_caller_turn_uses_canned_reply_and_skips_the_model(voice_agent, text):
    session = Mock()
    message = voice_agent.llm.ChatMessage(role="user", content=[text])
    with pytest.raises(voice_agent.StopResponse):
        asyncio.run(voice_agent.Broker.on_user_turn_completed(SimpleNamespace(session=session),
                                                               None, message))
    session.say.assert_called_once_with(voice_agent.RESTRICTED_REPLY, add_to_chat_ctx=False)


@pytest.mark.parametrize("text", ["My budget is flexible", "Can I visit this weekend?"])
def test_non_restricted_turn_can_continue(voice_agent, text):
    session = Mock()
    message = voice_agent.llm.ChatMessage(role="user", content=[text])
    asyncio.run(voice_agent.Broker.on_user_turn_completed(SimpleNamespace(session=session),
                                                          None, message))
    session.say.assert_not_called()


@pytest.mark.parametrize("result", [{}, {"id": 1}])
def test_visit_request_only_reported_recorded_with_backend_receipt(voice_agent, monkeypatch,
                                                                 result):
    backend = Mock(return_value=result)
    monkeypatch.setattr(voice_agent, "post", backend)
    reply = asyncio.run(voice_agent.Broker().book_site_visit(None, "Test site", "Monday at noon"))
    if result:
        assert reply == "The visit request was recorded. Its time is not confirmed."
    else:
        assert reply == "I couldn't verify that the visit was recorded."


@pytest.mark.parametrize("tool_name, args", [
    ("book_site_visit", ("Test site", "Monday at noon")),
    ("hand_over", ("Caller asked for a person",)),
])
def test_backend_failure_does_not_promise_a_visit_or_handover(voice_agent, monkeypatch,
                                                           tool_name, args):
    monkeypatch.setattr(voice_agent, "post", Mock(side_effect=OSError))
    tool = getattr(voice_agent.Broker(), tool_name)
    reply = asyncio.run(tool(None, *args))
    assert reply.startswith("I couldn't verify that ")
